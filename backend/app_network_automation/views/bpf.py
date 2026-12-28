import csv
import hashlib
import io
import ipaddress
import json
import re
import socket
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from pathlib import Path
from decimal import Decimal, InvalidOperation
import logging
logger = logging.getLogger(__name__)
from django.conf import settings
from django.db import IntegrityError
from django.db.models import Q
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.http import StreamingHttpResponse
from django.db.models import F, Q, ExpressionWrapper, FloatField
from netmiko import ConnectHandler
from ..models import (
    Device, CommandTemplate, CollectEvent,
    DataCenter, Rack,
    DevicePort, Subnet, IPRecord, IPChangeLog,
    _fmt_dt, OidTemplate, BackupRecord,
    BpfFilterTemplate, BpfScene,
)
from ..utils import (
    collect_device_info,
    open_config_session,
    exec_config_command,
    close_config_session,
    save_config_on_session,
    backup_device_config,
    snmp_query,
    icmp_ping,
    tcp_port_probe,
    icmp_traceroute,
    ssh_probe,
    telnet_probe,
    build_topology,
    classify_connect_error,
    collect_lldp_neighbors,
    collect_aggregations,
    collect_interface_rates,
    DISABLED_ALGORITHMS_FOR_LEGACY,
)
ALLOWED_NETMIKO_TYPES = {
    '',
    'cisco_ios', 'cisco_xe', 'cisco_xr', 'cisco_nxos',
    'huawei', 'huawei_vrp', 'huawei_vrp8', 'huawei_vrpv8',
    'juniper_junos',
    'hp_comware', 'h3c_comware',
    'linux', 'linux_ssh',
}
VALID_IP_STATUS = ('used', 'free', 'reserved', 'conflict')
_METRIC_FAIL_STATE = {}
_METRIC_FAIL_LOCK = threading.Lock()
_METRIC_FAIL_THRESHOLD = 3
_METRIC_SKIP_SECONDS = 1800
_DEVICE_SORT_MAP = {
    'ip': 'ip_address',
    'name': 'name',
    'type': 'device_category',
    'vendor': 'vendor',
    'model': 'model',
    'serial': 'serial_number',
    'os': 'os_type',
    'version': 'os_version',
    'user': 'username',
    'status': 'status',

    'cpu': 'cpu_usage',
    'mem': 'mem_usage',
    'temp': 'temperature',
    'fan': 'fan_status',
    'power': 'power_status',
    'uptime': 'uptime',

    'asset_code': 'asset_code',
    'lifecycle': 'lifecycle',
    'warranty': 'warranty_until',
    'purchase': 'purchase_date',
    'owner': 'owner',
    'department': 'department',
    'supplier': 'supplier',
    'price': 'price',
}
_TOPO_TASKS = {}  # task_id -> {status, started, finished, error, result}
_TOPO_TASKS_LOCK = threading.Lock()
_TOPO_TASK_TTL = 600
_PORT_EXTRA_KEYS = {
    'members', 'lag_mode',
    'stack_group', 'stack_member', 'stack_priority',
}
_COLLECT_LOCKS = {}
_COLLECT_LOCKS_GUARD = threading.Lock()


@require_http_methods(['GET'])
def api_bpf_template_list(request):
    qs = BpfFilterTemplate.objects.all()
    return JsonResponse({
        'ok': True,
        'templates': [t.to_dict() for t in qs],
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_bpf_template_add(request):
    from .common import _safe_int, _to_bool
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    group = (body.get('group') or '').strip()
    label = (body.get('label') or '').strip()
    expr = (body.get('expr') or '').strip()

    if not group or not label or not expr:
        return JsonResponse({'ok': False, 'error': '分组、名称、表达式必填'}, status=400)

    t = BpfFilterTemplate.objects.create(
        group=group,
        group_hint=(body.get('group_hint') or '').strip(),
        label=label,
        expr=expr,
        desc=(body.get('desc') or '').strip(),
        order=_safe_int(body.get('order'), default=0),
        enabled=_to_bool(body.get('enabled'), True),
    )
    return JsonResponse({'ok': True, 'id': t.id})


@csrf_exempt
@require_http_methods(['POST'])
def api_bpf_template_update(request, pk):
    from .common import _safe_int, _to_bool
    try:
        t = BpfFilterTemplate.objects.get(id=pk)
    except BpfFilterTemplate.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '模板不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    if 'group' in body:      t.group = (body['group'] or '').strip()
    if 'group_hint' in body: t.group_hint = (body['group_hint'] or '').strip()
    if 'label' in body:      t.label = (body['label'] or '').strip()
    if 'expr' in body:       t.expr = (body['expr'] or '').strip()
    if 'desc' in body:       t.desc = (body['desc'] or '').strip()
    if 'order' in body:      t.order = _safe_int(body['order'], default=0)
    if 'enabled' in body:    t.enabled = _to_bool(body['enabled'])
    t.save()
    return JsonResponse({'ok': True})


@csrf_exempt
@require_http_methods(['POST'])
def api_bpf_template_delete(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的模板'}, status=400)

    deleted, _ = BpfFilterTemplate.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


@require_http_methods(['GET'])
def api_bpf_scene_list(request):
    qs = BpfScene.objects.all()
    return JsonResponse({
        'ok': True,
        'scenes': [s.to_dict() for s in qs],
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_bpf_scene_add(request):
    from .common import _safe_int, _to_bool
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    title = (body.get('title') or '').strip()
    if not title:
        return JsonResponse({'ok': False, 'error': '场景标题必填'}, status=400)

    steps = body.get('steps') or []
    if not isinstance(steps, list):
        steps = []

    s = BpfScene.objects.create(
        title=title,
        desc=(body.get('desc') or '').strip(),
        steps=steps,
        order=_safe_int(body.get('order'), default=0),
        enabled=_to_bool(body.get('enabled'), True),
    )
    return JsonResponse({'ok': True, 'id': s.id})


@csrf_exempt
@require_http_methods(['POST'])
def api_bpf_scene_update(request, pk):
    from .common import _safe_int, _to_bool
    try:
        s = BpfScene.objects.get(id=pk)
    except BpfScene.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '案例不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    if 'title' in body:   s.title = (body['title'] or '').strip()
    if 'desc' in body:    s.desc = (body['desc'] or '').strip()
    if 'order' in body:   s.order = _safe_int(body['order'], default=0)
    if 'enabled' in body: s.enabled = _to_bool(body['enabled'])
    if 'steps' in body and isinstance(body['steps'], list):
        s.steps = body['steps']
    s.save()
    return JsonResponse({'ok': True})


@csrf_exempt
@require_http_methods(['POST'])
def api_bpf_scene_delete(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的案例'}, status=400)

    deleted, _ = BpfScene.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


@require_http_methods(['GET'])
def api_bpf_bootstrap(request):
    templates = BpfFilterTemplate.objects.filter(enabled=True)
    scenes = BpfScene.objects.filter(enabled=True)

    return JsonResponse({
        'ok': True,
        'templates': [t.to_dict() for t in templates],
        'scenes': [s.to_dict() for s in scenes],
    })
