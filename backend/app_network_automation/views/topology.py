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


def _refresh_node_status(nodes):
    """
    从数据库重新读取设备状态，覆盖 nodes 里的 status 字段。

    背景：
        拓扑结构（links / device_neighbors / 节点基础信息）可以缓存 1 小时，
        但节点状态（online / alarm / offline）应该每次请求时都反映最新的
        设备监控数据，否则设备上下线后需要重新采集整个拓扑才能看到变化。

    参数：
        nodes: build_topology() 返回的节点列表（会就地修改其 status）
    """
    from .common import _compute_device_status
    if not nodes:
        return

    devices = {d.ip_address: d for d in Device.objects.filter(is_managed=True)}

    for n in nodes:
        d = devices.get(n['id'])
        if d:
            status, _ = _compute_device_status(d)
            n['status'] = status


def _cleanup_old_topo_tasks():
    now = time.time()
    with _TOPO_TASKS_LOCK:
        expired = [
            tid for tid, t in _TOPO_TASKS.items()
            if now - t['started'] > _TOPO_TASK_TTL
        ]
        for tid in expired:
            _TOPO_TASKS.pop(tid, None)


def _run_topo_task(task_id):
    """后台线程：执行一次完整的拓扑采集（不阻塞 HTTP 请求）"""
    try:
        data = build_topology(force=True)
        result = {
            'nodes': data.get('nodes', []),
            'links': data.get('links', []),
            'device_neighbors': data.get('device_neighbors', {}),
        }
        with _TOPO_TASKS_LOCK:
            t = _TOPO_TASKS.get(task_id)
            if t:
                t.update({
                    'status': 'done',
                    'finished': time.time(),
                    'result': result,
                })
    except Exception as e:
        print(f'[topo-task] 采集失败: {e}')
        with _TOPO_TASKS_LOCK:
            t = _TOPO_TASKS.get(task_id)
            if t:
                t.update({
                    'status': 'error',
                    'finished': time.time(),
                    'error': str(e),
                })


@require_http_methods(['GET'])
def api_lldp_topology(request):
    force = request.GET.get('force') == '1'
    refresh_status = request.GET.get('refresh_status') == '1'

    if force:
        _cleanup_old_topo_tasks()

        with _TOPO_TASKS_LOCK:
            for tid, t in _TOPO_TASKS.items():
                if t['status'] == 'running':
                    return JsonResponse({
                        'ok': True,
                        'async': True,
                        'task_id': tid,
                        'status': 'running',
                        'started': t['started'],
                    })

            task_id = str(uuid.uuid4())
            _TOPO_TASKS[task_id] = {
                'status': 'running',
                'started': time.time(),
                'finished': None,
                'error': None,
                'result': None,
            }

        threading.Thread(
            target=_run_topo_task, args=(task_id,), daemon=True
        ).start()

        return JsonResponse({
            'ok': True,
            'async': True,
            'task_id': task_id,
            'status': 'running',
            'started': _TOPO_TASKS[task_id]['started'],
        })

    try:
        data = build_topology(force=False)
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)

    _refresh_node_status(data['nodes'])

    current_ips = set(Device.objects.filter(is_managed=True).values_list('ip_address', flat=True))

    data['nodes'] = [n for n in data['nodes'] if n.get('ip') in current_ips]
    data['links'] = [l for l in data['links'] if l.get('source') in current_ips and l.get('target') in current_ips]

    filtered_neighbors = {}
    for k, v in data.get('device_neighbors', {}).items():
        if k in current_ips:
            filtered_neighbors[k] = v
    data['device_neighbors'] = filtered_neighbors

    return JsonResponse({
        'ok': True,
        'nodes': data['nodes'],
        'links': data['links'],
        'device_neighbors': data.get('device_neighbors', {}),
    })


@require_http_methods(['GET'])
def api_lldp_topology_status(request):
    _cleanup_old_topo_tasks()

    task_id = request.GET.get('task_id')
    if not task_id:
        return JsonResponse({'ok': False, 'error': '缺少 task_id'}, status=400)

    with _TOPO_TASKS_LOCK:
        t = _TOPO_TASKS.get(task_id)
        if t:
            status = t['status']
            started = t['started']
            finished = t['finished']
            error = t['error']
            result = t.get('result') or {}
        else:
            status = started = finished = error = None
            result = {}

    if status is None:
        return JsonResponse({'ok': False, 'error': '任务不存在或已过期'}, status=404)

    if status == 'running':
        return JsonResponse({
            'ok': True,
            'status': 'running',
            'elapsed': int(time.time() - started),
        })

    if status == 'error':
        return JsonResponse({
            'ok': True,
            'status': 'error',
            'error': error or '未知错误',
            'elapsed': int((finished or time.time()) - started),
        })

    result = t.get('result') or {}
    nodes = result.get('nodes', [])

    _refresh_node_status(nodes)

    current_ips = set(Device.objects.filter(is_managed=True).values_list('ip_address', flat=True))
    nodes = [n for n in nodes if n.get('ip') in current_ips]

    links = result.get('links', [])
    links = [l for l in links if l.get('source') in current_ips and l.get('target') in current_ips]

    device_neighbors = result.get('device_neighbors', {})
    filtered_neighbors = {}
    for k, v in device_neighbors.items():
        if k in current_ips:
            filtered_neighbors[k] = v

    return JsonResponse({
        'ok': True,
        'status': 'done',
        'elapsed': int((finished or time.time()) - started),
        'nodes': nodes,
        'links': links,
        'device_neighbors': filtered_neighbors,
    })
