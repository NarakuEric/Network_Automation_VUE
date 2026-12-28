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


def _refresh_device_metrics(device):
    from .common import _metric_fail_check, _metric_fail_on_auth, _metric_fail_on_success
    skip, remaining = _metric_fail_check(device.id)
    if skip:
        logger.info(
            '[metrics] %s (%s) 熔断中（还剩 %d 秒），跳过',
            device.name, device.ip_address, remaining,
        )
        return False

    try:
        info = collect_device_info(
            device.ip_address,
            device.username,
            device.password,
            device.port,
            device_type=device.netmiko_type or None,
            with_lldp=False,
            with_metrics=True,
        )
    except Exception as e:
        code, msg = classify_connect_error(e)
        logger.warning(
            '[metrics] %s (%s) 采集失败 [%s]: %s',
            device.name, device.ip_address, code, msg,
        )
        if code == 'auth':
            tripped, count = _metric_fail_on_auth(device)
            if tripped:
                logger.error(
                    '[metrics] %s (%s) 连续 %d 次认证失败，'
                    '熔断 %d 分钟。请立即检查数据库中的密码！',
                    device.name, device.ip_address, count,
                    _METRIC_SKIP_SECONDS // 60,
                )
        return False

    if not info or not info.get('netmiko_type'):
        logger.warning(
            '[metrics] %s (%s) 采集返回空信息（设备类型未识别）',
            device.name, device.ip_address,
        )
        return False

    metrics = info.get('metrics') or {}
    if not metrics:
        logger.info(
            '[metrics] %s (%s) 连接成功但未采到任何指标',
            device.name, device.ip_address,
        )
        _metric_fail_on_success(device)
        return False

    _metric_fail_on_success(device)

    device.cpu_usage = metrics.get('cpu')
    device.mem_usage = metrics.get('mem')
    device.temperature = metrics.get('temp')
    device.fan_status = metrics.get('fan', '') or ''
    device.power_status = metrics.get('power', '') or ''
    device.uptime = metrics.get('uptime', '') or ''
    device.save(update_fields=[
        'cpu_usage', 'mem_usage', 'temperature',
        'fan_status', 'power_status', 'uptime',
    ])

    try:
        from ..models import DeviceMetricsHistory
        DeviceMetricsHistory.objects.create(
            device=device,
            cpu_usage=device.cpu_usage,
            mem_usage=device.mem_usage,
            temperature=device.temperature,
        )
    except Exception as e:
        logger.warning(
            '[metrics] %s (%s) 写入历史数据失败: %s',
            device.name, device.ip_address, e,
        )

    return True


@require_http_methods(['GET'])
def api_monitor_list(request):
    from .common import _apply_device_sort, _compute_device_status, _managed_devices
    sort_field = (request.GET.get('sort') or 'ip').strip()
    order = (request.GET.get('order') or 'asc').strip().lower()
    if order not in ('asc', 'desc'):
        order = 'asc'

    qs = _managed_devices().filter(monitor_updated__isnull=False)
    items_all = _apply_device_sort(qs, sort_field, order)
    total = len(items_all)

    try:
        page = max(1, int(request.GET.get('page') or 1))
        size = min(1000, max(1, int(request.GET.get('size') or 20)))
    except (TypeError, ValueError):
        page, size = 1, 20

    start = (page - 1) * size
    items = items_all[start:start + size]

    result = []
    for d in items:
        status, _ = _compute_device_status(d)
        result.append({
            'id': d.id,
            'name': d.name,
            'ip': d.ip_address,
            'type': d.device_category,
            'vendor': d.vendor or '待识别',
            'model': d.model or '—',
            'cpu': d.cpu_usage if d.cpu_usage is not None else 0,
            'mem': d.mem_usage if d.mem_usage is not None else 0,
            'temp': d.temperature if d.temperature is not None else 0,
            'fan': d.fan_status or 'unknown',
            'power': d.power_status or 'unknown',
            'uptime': d.uptime or '—',
            'updated_at': (d.monitor_updated.strftime('%Y-%m-%d %H:%M:%S') if d.monitor_updated else ''),
            'status': status,
        })

    return JsonResponse({
        'ok': True,
        'total': total,
        'page': page,
        'size': size,
        'devices': result
    })


@require_http_methods(['GET'])
def api_monitor_history(request):
    """GET /api/monitor/history/ —— 获取设备的监控历史趋势数据"""
    from .common import _safe_int
    device_id = request.GET.get('device_id')
    hours = _safe_int(request.GET.get('hours'), default=24, lo=1, hi=720)

    if not device_id:
        return JsonResponse({'ok': False, 'error': '缺少 device_id'}, status=400)

    start_time = timezone.now() - timedelta(hours=hours)

    from ..models import DeviceMetricsHistory
    qs = DeviceMetricsHistory.objects.filter(
        device_id=device_id,
        created_at__gte=start_time
    ).order_by('created_at')

    data = []
    for h in qs:
        data.append({
            'time': _fmt_dt(h.created_at),
            'cpu': h.cpu_usage,
            'mem': h.mem_usage,
            'temp': h.temperature,
        })

    return JsonResponse({'ok': True, 'data': data})


@require_http_methods(['GET'])
def api_dashboard_monitor_summary(request):
    qs = Device.objects.filter(is_managed=True, monitor_updated__isnull=False)
    top_devices = list(qs.annotate(
        total_usage=ExpressionWrapper(F('cpu_usage') + F('mem_usage'), output_field=FloatField())
    ).order_by('-total_usage')[:5])

    top5_data = [{
        'id': d.id,
        'name': d.name,
        'ip': d.ip_address,
        'cpu': d.cpu_usage or 0,
        'mem': d.mem_usage or 0,
    } for d in top_devices]

    alarms = qs.filter(
        Q(cpu_usage__gt=80) |
        Q(mem_usage__gt=90) |
        Q(temperature__gt=70) |
        Q(fan_status='err') |
        Q(power_status='err')
    ).order_by('-cpu_usage')[:20]

    alarm_data = []
    for d in alarms:
        reasons = []
        if d.cpu_usage and d.cpu_usage > 80: reasons.append(f"CPU {d.cpu_usage}%")
        if d.mem_usage and d.mem_usage > 90: reasons.append(f"MEM {d.mem_usage}%")
        if d.temperature and d.temperature > 70: reasons.append(f"温度 {d.temperature}°C")
        if d.fan_status == 'err': reasons.append("风扇异常")
        if d.power_status == 'err': reasons.append("电源异常")

        alarm_data.append({
            'id': d.id,
            'name': d.name,
            'ip': d.ip_address,
            'reasons': reasons,
        })

    return JsonResponse({
        'ok': True,
        'top5': top5_data,
        'alarms': alarm_data,
    })
