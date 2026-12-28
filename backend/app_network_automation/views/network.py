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
def api_snmp_get(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ip = (body.get('ip') or '').strip()
    oid = (body.get('oid') or '').strip()
    version = (body.get('version') or '2c').strip()
    operation = (body.get('operation') or 'get').strip().lower()

    if not ip or not oid:
        return JsonResponse({'ok': False, 'error': 'IP 和 OID 必填'}, status=400)

    if version not in ('1', '2c', '3'):
        return JsonResponse({'ok': False, 'error': 'SNMP 版本无效'}, status=400)

    if operation not in ('get', 'getnext', 'walk'):
        return JsonResponse({'ok': False, 'error': '操作类型无效'}, status=400)

    kwargs = {'version': version, 'operation': operation}

    if version == '3':
        kwargs['v3_user'] = (body.get('v3_user') or '').strip()
        kwargs['v3_level'] = (body.get('v3_level') or 'noAuthNoPriv').strip()
        kwargs['v3_auth_proto'] = (body.get('v3_auth_proto') or 'MD5').strip()
        kwargs['v3_auth_pass'] = body.get('v3_auth_pass') or ''
        kwargs['v3_priv_proto'] = (body.get('v3_priv_proto') or 'DES').strip()
        kwargs['v3_priv_pass'] = body.get('v3_priv_pass') or ''

        if not kwargs['v3_user']:
            return JsonResponse({'ok': False, 'error': 'v3 用户名必填'}, status=400)

        lvl = kwargs['v3_level']
        if lvl in ('authNoPriv', 'authPriv') and not kwargs['v3_auth_pass']:
            return JsonResponse({'ok': False, 'error': 'v3 认证密码必填'}, status=400)
        if lvl == 'authPriv' and not kwargs['v3_priv_pass']:
            return JsonResponse({'ok': False, 'error': 'v3 加密密码必填'}, status=400)
    else:
        community = (body.get('community') or '').strip()
        if not community:
            return JsonResponse({'ok': False, 'error': '团体名必填'}, status=400)
        kwargs['community'] = community

    try:
        result = snmp_query(ip, oid, **kwargs)
    except Exception as e:
        return JsonResponse({'ok': False, 'error': f'服务端异常：{e}'}, status=500)

    return JsonResponse(result)


@csrf_exempt
@require_http_methods(['POST'])
def api_icmp_ping(request):
    """POST /api/icmp/ping/ —— ICMP ping 测试。"""
    from .common import _safe_int
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = (body.get('host') or '').strip()
    count = body.get('count', 4)
    timeout_ms = body.get('timeout', 1000)
    size = body.get('size', 56)

    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    count = _safe_int(count, default=None, lo=1, hi=20)
    timeout_ms = _safe_int(timeout_ms, default=None, lo=100, hi=30000)
    size = _safe_int(size, default=None, lo=8, hi=65500)
    if count is None or timeout_ms is None or size is None:
        return JsonResponse(
            {'ok': False, 'error': '参数范围无效（count 1~20，timeout 100~30000，size 8~65500）'},
            status=400,
        )

    return JsonResponse(icmp_ping(host, count=count,
                                  timeout_ms=timeout_ms, size=size))


@csrf_exempt
@require_http_methods(['POST'])
def api_tcp_probe(request):
    """POST /api/net/tcp/ —— TCP 端口探测。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = (body.get('host') or '').strip()
    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    ports = body.get('ports') or '22'
    try:
        timeout_ms = int(body.get('timeout') or 2000)
    except (TypeError, ValueError):
        timeout_ms = 2000

    grab_banner = bool(body.get('grab_banner', True))

    return JsonResponse(tcp_port_probe(
        host, ports, timeout_ms=timeout_ms, grab_banner=grab_banner,
    ))


@csrf_exempt
@require_http_methods(['POST'])
def api_traceroute(request):
    """POST /api/net/traceroute/ —— 路由追踪。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = (body.get('host') or '').strip()
    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    try:
        max_hops = int(body.get('max_hops') or 30)
        timeout_ms = int(body.get('timeout') or 2000)
    except (TypeError, ValueError):
        max_hops, timeout_ms = 30, 2000

    return JsonResponse(icmp_traceroute(host, max_hops=max_hops,
                                        timeout_ms=timeout_ms))


@csrf_exempt
@require_http_methods(['POST'])
def api_ssh_probe(request):
    """POST /api/net/ssh/ —— SSH 服务测试。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = (body.get('host') or '').strip()
    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    try:
        port = int(body.get('port') or 22)
        timeout_ms = int(body.get('timeout') or 5000)
    except (TypeError, ValueError):
        port, timeout_ms = 22, 5000

    return JsonResponse(ssh_probe(host, port=port, timeout_ms=timeout_ms))


@csrf_exempt
@require_http_methods(['POST'])
def api_telnet_probe(request):
    """POST /api/net/telnet/ —— Telnet 服务测试。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = (body.get('host') or '').strip()
    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    try:
        port = int(body.get('port') or 23)
        timeout_ms = int(body.get('timeout') or 5000)
    except (TypeError, ValueError):
        port, timeout_ms = 23, 5000

    return JsonResponse(telnet_probe(host, port=port, timeout_ms=timeout_ms))


def _probe_device_alive(device, timeout=3):
    if not device.ip_address:
        return False

    port = device.port or 22
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        rc = s.connect_ex((device.ip_address, port))
        if rc != 0:
            return False

        try:
            s.settimeout(1.5)
            banner = s.recv(256)
            return banner.startswith(b'SSH-')
        except socket.timeout:
            return True
    except Exception:
        return False
    finally:
        try:
            s.shutdown(socket.SHUT_WR)
        except Exception:
            pass
        try:
            s.close()
        except Exception:
            pass
