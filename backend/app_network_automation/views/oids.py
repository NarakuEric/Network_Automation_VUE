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
def api_oid_list(request):
    qs = OidTemplate.objects.all()
    return JsonResponse({
        'ok': True,
        'oids': [o.to_dict() for o in qs],
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_oid_add(request):
    from .common import _to_bool
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    name = (body.get('name') or '').strip()
    oid = (body.get('oid') or '').strip()
    if not name or not oid:
        return JsonResponse({'ok': False, 'error': '名称和 OID 必填'}, status=400)

    valid_vendors = [c[0] for c in OidTemplate.VENDORS]
    vendor = (body.get('vendor') or '').strip()
    if vendor not in valid_vendors:
        return JsonResponse({'ok': False, 'error': '厂商无效'}, status=400)

    o = OidTemplate.objects.create(
        name=name,
        oid=oid,
        vendor=vendor,
        category=(body.get('category') or '').strip(),
        description=(body.get('description') or '').strip(),
        enabled=_to_bool(body.get('enabled'), True),
    )
    return JsonResponse({'ok': True, 'oid': o.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_oid_update(request, pk):
    from .common import _to_bool
    try:
        o = OidTemplate.objects.get(id=pk)
    except OidTemplate.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'OID 记录不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    if 'name' in body:        o.name = (body['name'] or '').strip()
    if 'oid' in body:         o.oid = (body['oid'] or '').strip()
    if 'vendor' in body:
        valid_vendors = [c[0] for c in OidTemplate.VENDORS]
        v = (body['vendor'] or '').strip()
        if v in valid_vendors:
            o.vendor = v
    if 'category' in body:    o.category = (body['category'] or '').strip()
    if 'description' in body: o.description = (body['description'] or '').strip()
    if 'enabled' in body:     o.enabled = _to_bool(body['enabled'])
    o.save()

    return JsonResponse({'ok': True, 'oid': o.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_oid_delete(request):
    """POST /api/oids/delete/ —— 批量删除 OID 记录。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的记录'}, status=400)

    deleted, _ = OidTemplate.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})
