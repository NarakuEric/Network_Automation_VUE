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
def api_command_list(request):
    qs = CommandTemplate.objects.all().order_by('vendor', 'category', 'name')
    return JsonResponse({
        'ok': True,
        'commands': [{
            'id': c.id,
            'name': c.name,
            'vendor': c.vendor,
            'vendorLabel': c.get_vendor_display(),
            'command': c.command,
            'category': c.category,
            'description': c.description,
            'enabled': c.enabled,
            'updated': c.updated_at.strftime('%Y-%m-%d %H:%M:%S'),
        } for c in qs],
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_command_add(request):
    """POST /api/commands/add/ —— 新建命令模板。"""
    from .common import _to_bool
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    name = (body.get('name') or '').strip()
    command = (body.get('command') or '').strip()
    vendor = (body.get('vendor') or '').strip()

    if not name or not command:
        return JsonResponse({'ok': False, 'error': '名称和命令必填'}, status=400)

    if vendor not in ['', 'cisco', 'huawei', 'h3c', 'juniper', 'linux']:
        return JsonResponse({'ok': False, 'error': '厂商无效'}, status=400)

    c = CommandTemplate.objects.create(
        name=name,
        vendor=vendor,
        command=command,
        category=(body.get('category') or '').strip(),
        description=(body.get('description') or '').strip(),
        enabled=_to_bool(body.get('enabled'), True),
    )
    return JsonResponse({'ok': True, 'id': c.id})


@csrf_exempt
@require_http_methods(['POST'])
def api_command_update(request, pk):
    """POST /api/commands/<pk>/update/ —— 更新命令模板。"""
    from .common import _to_bool
    try:
        c = CommandTemplate.objects.get(id=pk)
    except CommandTemplate.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '命令不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    if 'name' in body:
        v = (body['name'] or '').strip()
        if v:
            c.name = v
    if 'vendor' in body:
        v = (body['vendor'] or '').strip()
        if v not in ['', 'cisco', 'huawei', 'h3c', 'juniper', 'linux']:
            return JsonResponse({'ok': False, 'error': '厂商无效'}, status=400)
        c.vendor = v
    if 'command' in body:
        v = (body['command'] or '').strip()
        if v:
            c.command = v
    if 'category' in body:
        c.category = (body['category'] or '').strip()
    if 'description' in body:
        c.description = (body['description'] or '').strip()
    if 'enabled' in body:
        c.enabled = _to_bool(body['enabled'], c.enabled)
    c.save()

    return JsonResponse({'ok': True})


@csrf_exempt
@require_http_methods(['POST'])
def api_command_delete(request):
    """POST /api/commands/delete/ —— 批量删除命令模板。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的命令'}, status=400)

    deleted, _ = CommandTemplate.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


@require_http_methods(['GET'])
def api_event_list(request):
    qs = CollectEvent.objects.prefetch_related('commands').order_by('-created_at')
    events = []
    for e in qs:
        cmds = list(e.commands.all())
        events.append({
            'id': e.id,
            'name': e.name,
            'description': e.description,
            'enabled': e.enabled,
            'commandIds': [c.id for c in cmds],
            'commandCount': len(cmds),
            'updated': e.updated_at.strftime('%Y-%m-%d %H:%M:%S'),
        })
    return JsonResponse({'ok': True, 'events': events})


@csrf_exempt
@require_http_methods(['POST'])
def api_event_add(request):
    from .common import _to_bool
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    name = (body.get('name') or '').strip()
    command_ids = body.get('command_ids') or []

    if not name:
        return JsonResponse({'ok': False, 'error': '事件名称必填'}, status=400)
    if not isinstance(command_ids, list) or not command_ids:
        return JsonResponse({'ok': False, 'error': '至少选一条命令'}, status=400)

    e = CollectEvent.objects.create(
        name=name,
        description=(body.get('description') or '').strip(),
        enabled=_to_bool(body.get('enabled'), True),
    )
    e.commands.set(CommandTemplate.objects.filter(id__in=command_ids))

    return JsonResponse({'ok': True, 'id': e.id})


@csrf_exempt
@require_http_methods(['POST'])
def api_event_update(request, pk):
    from .common import _to_bool
    try:
        e = CollectEvent.objects.get(id=pk)
    except CollectEvent.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '事件不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    if 'name' in body:
        v = (body['name'] or '').strip()
        if v:
            e.name = v
    if 'description' in body:
        e.description = (body['description'] or '').strip()
    if 'enabled' in body:
        e.enabled = _to_bool(body['enabled'], e.enabled)
    e.save()

    command_ids = body.get('command_ids')
    if isinstance(command_ids, list) and command_ids:
        e.commands.set(CommandTemplate.objects.filter(id__in=command_ids))

    return JsonResponse({'ok': True})


@csrf_exempt
@require_http_methods(['POST'])
def api_event_delete(request):
    """POST /api/events/delete/ —— 批量删除执行事件。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的事件'}, status=400)

    deleted, _ = CollectEvent.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


def _exec_show_command(conn, command, device_type):
    try:
        if device_type.startswith(('cisco', 'hp', 'h3c')):
            conn.send_command('terminal length 0', read_timeout=10)
        elif device_type.startswith('huawei'):
            conn.send_command('screen-length 0 temporary', read_timeout=10)
        elif device_type.startswith('juniper'):
            conn.send_command('set cli screen-length 0', read_timeout=10)
    except Exception:
        pass

    try:
        out = conn.send_command(command, read_timeout=120)
        return True, out, ''
    except Exception as e:
        return False, '', f'{type(e).__name__}: {e}'


@csrf_exempt
@require_http_methods(['POST'])
def api_collect_exec(request):
    from .backup import _save_backup_to_disk
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    device_id = body.get('device_id')
    event_id = body.get('event_id')

    if not device_id or not event_id:
        return JsonResponse({'ok': False, 'error': '缺少参数'}, status=400)

    try:
        device = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    try:
        event = CollectEvent.objects.get(id=event_id)
    except CollectEvent.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '事件不存在'}, status=404)

    device_type = device.netmiko_type or ''
    device_vendor = ''

    if device_type.startswith('hp') or device_type.startswith('h3c'):
        device_vendor = 'h3c'
    elif device_type.startswith('cisco'):
        device_vendor = 'cisco'
    elif device_type.startswith('huawei'):
        device_vendor = 'huawei'
    elif device_type.startswith('juniper'):
        device_vendor = 'juniper'
    elif device_type.startswith('linux'):
        device_vendor = 'linux'

    commands = []
    for c in event.commands.all().order_by('id'):
        if not c.enabled:
            continue
        if not c.vendor:
            commands.append(c)
        elif c.vendor == device_vendor:
            commands.append(c)

    if not commands:
        return JsonResponse({
            'ok': False,
            'error': f'事件 "{event.name}" 没有适用于 '
                     f'{device.vendor or device_type} 的命令',
        }, status=400)

    base = {
        'host': device.ip_address,
        'username': device.username,
        'password': device.password,
        'port': device.port,
        'timeout': 15,
        'device_type': device_type,
        'disabled_algorithms': DISABLED_ALGORITHMS_FOR_LEGACY,
    }

    try:
        conn = ConnectHandler(**base)
    except Exception as e:
        code, msg = classify_connect_error(e)
        return JsonResponse({'ok': False, 'error': msg, 'code': code}, status=400)

    results = []
    try:
        for c in commands:
            ok, output, err = _exec_show_command(conn, c.command, device_type)
            results.append({
                'command_id': c.id,
                'command_name': c.name,
                'command': c.command,
                'output': output,
                'ok': ok,
                'error': err,
            })
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass

    try:
        ts = timezone.now().strftime('%Y%m%d-%H%M%S')
        filename = re.sub(r'[^\w\.\-]', '_',
                          f'{device.name}-{event.name}-{ts}.txt')

        parts = []
        parts.append(f'# 设备 : {device.name} ({device.ip_address})')
        parts.append(f'# 事件 : {event.name}')
        parts.append(f'# 时间 : {timezone.now().strftime("%Y-%m-%d %H:%M:%S")}')
        parts.append('')
        for i, x in enumerate(results):
            state = 'OK' if x.get('ok') else 'FAILED'
            parts.append(f'===== [{i + 1}] {x.get("command_name", "")} ({state}) =====')
            parts.append(f'$ {x.get("command", "")}')
            if x.get('ok'):
                parts.append(x.get('output') or '')
            else:
                parts.append(f'!!! ERROR: {x.get("error", "")}')
            parts.append('')

        content = '\n'.join(parts)

        _save_backup_to_disk(
            device=device,
            backup_type='collect',
            filename=filename,
            content=content,
            note=f'事件：{event.name}',
        )
    except Exception as e:
        print(f'[collect-save] 持久化失败: {e}')

    return JsonResponse({
        'ok': True,
        'device': {
            'id': device.id,
            'name': device.name,
            'ip': device.ip_address,
            'vendor': device.vendor,
        },
        'event': {
            'id': event.id,
            'name': event.name,
        },
        'results': results,
    })
