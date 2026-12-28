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


@csrf_exempt
@require_http_methods(['POST'])
def api_config_connect(request):
    """
    POST /api/config/connect/

    请求体：
        { device_id }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    device_id = body.get('device_id')
    if not device_id:
        return JsonResponse({'ok': False, 'error': '未指定设备'}, status=400)

    try:
        device = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    try:
        session_id, elapsed, device_type, cli = open_config_session(device)
    except Exception as e:
        code, msg = classify_connect_error(e)
        return JsonResponse({'ok': False, 'error': msg, 'code': code}, status=400)

    return JsonResponse({
        'ok': True,
        'session_id': session_id,
        'elapsed': elapsed,
        'device_type': device_type,
        'vendor': device.vendor,
        'cli': cli,
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_config_exec(request):
    """
    POST /api/config/exec/

    请求体：
        { session_id, command }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    session_id = body.get('session_id')
    command = (body.get('command') or '').strip()

    if not session_id or not command:
        return JsonResponse({'ok': False, 'error': '缺少参数'}, status=400)

    try:
        output = exec_config_command(session_id, command) or ''
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)

    err = None
    low = output.lower()
    for kw in ('unrecognized', 'invalid input', 'syntax error',
               'incomplete command', 'ambiguous command', 'error:'):
        if kw in low:
            err = '设备拒绝了该命令'
            break

    return JsonResponse({'ok': True, 'output': output, 'error': err})


@csrf_exempt
@require_http_methods(['POST'])
def api_config_save(request):
    """
    POST /api/config/save/

    请求体：
        { session_id }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    session_id = body.get('session_id')
    if not session_id:
        return JsonResponse({'ok': False, 'error': '缺少 session_id'}, status=400)

    try:
        output = save_config_on_session(session_id)
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)

    return JsonResponse({'ok': True, 'output': output})


@csrf_exempt
@require_http_methods(['POST'])
def api_config_disconnect(request):
    """
    POST /api/config/disconnect/

    请求体：
        { session_id }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    session_id = body.get('session_id')
    if session_id:
        close_config_session(session_id)

    return JsonResponse({'ok': True})
