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


def _clean_speed(s):
    """过滤 '—' / '-' / '未知' 这类占位符，返回真正的速率字符串或空字符串。"""
    s = (s or '').strip()
    if s in ('', '—', '-', '未知', 'unknown', 'n/a', 'N/A'):
        return ''
    return s


def _clean_extra(raw):
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        if k not in _PORT_EXTRA_KEYS:
            continue
        if k == 'members':
            if isinstance(v, str):
                arr = [x.strip() for x in re.split(r'[,，\n\r]+', v) if x.strip()]
            elif isinstance(v, list):
                arr = [str(x).strip() for x in v if str(x).strip()]
            else:
                arr = []
            if arr:
                out['members'] = arr
        else:
            s = str(v).strip() if v is not None else ''
            if s:
                out[k] = s
    return out


@require_http_methods(['GET'])
def api_port_list(request):
    qs = DevicePort.objects.all()

    device_id = request.GET.get('device_id') or request.GET.get('device')
    if device_id:
        qs = qs.filter(device_id=device_id)

    qs = qs.select_related('device').order_by('device__name', 'id')

    return JsonResponse({
        'ok': True,
        'ports': [p.to_dict() for p in qs],
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_port_add(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    device_id = body.get('device_id')
    name = (body.get('name') or '').strip()
    if not device_id or not name:
        return JsonResponse({'ok': False, 'error': '设备和端口名必填'}, status=400)

    try:
        device = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    if DevicePort.objects.filter(device=device, name=name).exists():
        return JsonResponse(
            {'ok': False, 'error': f'端口 {name} 已存在'}, status=400)

    peer_device = None
    peer_name_text = ''
    if body.get('peer_device_id'):
        try:
            peer_device = Device.objects.get(id=body['peer_device_id'])
            peer_name_text = peer_device.name
        except Device.DoesNotExist:
            pass
    elif body.get('peer_device_name'):
        peer_name_text = body['peer_device_name'].strip()
        peer_device = Device.objects.filter(name__iexact=peer_name_text).first()

    try:
        port = DevicePort.objects.create(
            device=device,
            name=name,
            port_type=(body.get('port_type') or '').strip(),
            speed=(body.get('speed') or '').strip(),
            status=(body.get('status') or 'unknown').strip(),
            description=(body.get('description') or '').strip(),
            peer_device=peer_device,
            peer_device_text=peer_name_text,
            peer_port=(body.get('peer_port') or '').strip(),
            is_auto=False,
            extra=_clean_extra(body.get('extra')),
        )
    except IntegrityError:
        return JsonResponse(
            {'ok': False, 'error': f'端口 {name} 已存在'}, status=400)

    return JsonResponse({'ok': True, 'port': port.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_port_update(request, port_id):
    """POST /api/ports/<id>/update/ —— 更新端口。"""
    try:
        port = DevicePort.objects.get(id=port_id)
    except DevicePort.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '端口不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    if 'name' in body and body['name']:
        port.name = body['name'].strip()
    if 'port_type' in body:   port.port_type = (body['port_type'] or '').strip()
    if 'speed' in body:       port.speed = (body['speed'] or '').strip()
    if 'status' in body:      port.status = body['status']
    if 'description' in body: port.description = (body['description'] or '').strip()
    if 'peer_port' in body:   port.peer_port = (body['peer_port'] or '').strip()
    if 'extra' in body:       port.extra = _clean_extra(body['extra'])

    if 'peer_device_id' in body:
        if body['peer_device_id']:
            try:
                port.peer_device = Device.objects.get(id=body['peer_device_id'])
                port.peer_device_text = port.peer_device.name
            except Device.DoesNotExist:
                port.peer_device = None
                port.peer_device_text = ''
        else:
            port.peer_device = None
            port.peer_device_text = ''
    elif 'peer_device_name' in body:
        name = (body['peer_device_name'] or '').strip()
        port.peer_device_text = name
        if name:
            port.peer_device = Device.objects.filter(name__iexact=name).first()
        else:
            port.peer_device = None

    port.save()
    return JsonResponse({'ok': True, 'port': port.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_port_delete(request):
    """POST /api/ports/delete/ —— 批量删除端口。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定端口'}, status=400)

    deleted, _ = DevicePort.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


def _get_collect_lock(device_id):
    with _COLLECT_LOCKS_GUARD:
        if device_id not in _COLLECT_LOCKS:
            _COLLECT_LOCKS[device_id] = threading.Lock()
        return _COLLECT_LOCKS[device_id]


@csrf_exempt
@require_http_methods(['POST'])
def api_port_collect(request, device_id):
    """
    POST /api/ports/collect/<id>/

    从设备采集 LLDP 邻居 + 链路聚合信息，自动生成 / 更新端口记录。
    """
    try:
        device = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    if not device.is_managed:
        return JsonResponse(
            {'ok': False, 'error': '手动台账设备不支持自动采集端口，请手动添加'},
            status=400,
        )

    intf_rates = {}
    try:
        intf_rates = collect_interface_rates(device) or {}
    except Exception as e:
        print(f'[port-collect] {device.name} 速率采集失败: {e}')

    neighbors = []
    try:
        neighbors = collect_lldp_neighbors(device) or []
    except Exception as e:
        print(f'[port-collect] {device.name} LLDP 采集失败: {e}')

    aggs = {}
    try:
        aggs = collect_aggregations(device) or {}
    except Exception as e:
        print(f'[port-collect] {device.name} 聚合采集失败: {e}')

    port_to_agg = {}
    for gname, members in aggs.items():
        n = len(members or [])
        for m in (members or []):
            port_to_agg[str(m).strip().lower()] = (gname, n)

    created = 0
    updated = 0
    for nb in neighbors:
        local_port = (nb.get('local_port') or '').strip()
        if not local_port:
            continue

        peer_name = (nb.get('neighbor_name') or '').strip()
        peer_dev = None
        if peer_name:
            peer_dev = Device.objects.filter(ip_address=peer_name).first()
            if not peer_dev:
                peer_dev = Device.objects.filter(name__iexact=peer_name).first()
            if not peer_dev:
                short_name = peer_name.split('.')[0]
                peer_dev = Device.objects.filter(name__iexact=short_name).first()
            if not peer_dev:
                short_name = peer_name.split('.')[0]
                peer_dev = Device.objects.filter(name__icontains=short_name).first()

        agg_info = port_to_agg.get(local_port.lower())
        if agg_info:
            gname, mcount = agg_info
            port_type = '聚合成员'
            desc = f'属于 {gname}（{mcount} 口聚合）'
        else:
            port_type = ''
            desc = ''

        speed_val = _clean_speed(intf_rates.get(local_port, {}).get('speed', ''))

        try:
            obj, is_new = DevicePort.objects.get_or_create(
                device=device,
                name=local_port,
                defaults={
                    'peer_device': peer_dev,
                    'peer_device_text': peer_name,
                    'peer_port': (nb.get('neighbor_port') or '').strip(),
                    'status': 'up',
                    'port_type': port_type,
                    'description': desc,
                    'is_auto': True,
                    'speed': speed_val,
                },
            )
        except IntegrityError:
            obj = DevicePort.objects.get(device=device, name=local_port)
            is_new = False
        if is_new:
            created += 1
        else:
            rate_info = intf_rates.get(local_port, {})
            if rate_info.get('speed'):
                obj.speed = _clean_speed(rate_info['speed'])
            if peer_dev:
                obj.peer_device_text = peer_name
                obj.peer_device = peer_dev
            obj.peer_port = (nb.get('neighbor_port') or '').strip()
            obj.is_auto = True
            if agg_info:
                obj.port_type = port_type
                obj.description = desc
            obj.save()
            updated += 1

    agg_created = 0
    agg_updated = 0
    for gname, members in aggs.items():
        if not members:
            continue

        desc = '成员: ' + ', '.join(members)

        agg_speed = _clean_speed(intf_rates.get(gname, {}).get('speed', ''))

        try:
            obj, is_new = DevicePort.objects.get_or_create(
                device=device,
                name=gname,
                defaults={
                    'port_type': '聚合口',
                    'status': 'up',
                    'description': desc,
                    'is_auto': True,
                    'speed': agg_speed,
                },
            )
        except IntegrityError:
            obj = DevicePort.objects.get(device=device, name=gname)
            is_new = False
        if is_new:
            agg_created += 1
        else:
            obj.port_type = '聚合口'
            obj.description = desc
            obj.is_auto = True
            if intf_rates.get(gname, {}).get('speed'):
                obj.speed = _clean_speed(intf_rates[gname]['speed'])
            obj.save()
            agg_updated += 1

        member_desc = f'属于 {gname}（{len(members)} 口聚合）'
        for mname in members:
            mname = (mname or '').strip()
            if not mname:
                continue

            member_speed = _clean_speed(intf_rates.get(mname, {}).get('speed', ''))

            try:
                mobj, m_is_new = DevicePort.objects.get_or_create(
                    device=device,
                    name=mname,
                    defaults={
                        'port_type': '聚合成员',
                        'description': member_desc,
                        'status': 'up',
                        'is_auto': True,
                        'speed': member_speed,
                    },
                )
            except IntegrityError:
                mobj = DevicePort.objects.get(device=device, name=mname)
                m_is_new = False
            if m_is_new:
                agg_created += 1
            else:
                if not (mobj.port_type or '').strip():
                    mobj.port_type = '聚合成员'
                if not (mobj.description or '').strip():
                    mobj.description = member_desc
                if not (mobj.speed or '').strip() and member_speed:
                    mobj.speed = member_speed
                mobj.is_auto = True
                mobj.save()
                agg_updated += 1

    return JsonResponse({
        'ok': True,
        'created': created + agg_created,
        'updated': updated + agg_updated,
        'total': len(neighbors),
        'aggregations': len(aggs),
    })
