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
def api_datacenter_list(request):
    qs = DataCenter.objects.all().order_by('id')
    return JsonResponse({'ok': True, 'datacenters': [dc.to_dict() for dc in qs]})


@csrf_exempt
@require_http_methods(['POST'])
def api_datacenter_add(request):
    from .common import _safe_int
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    name = (body.get('name') or '').strip()
    if not name:
        return JsonResponse({'ok': False, 'error': '机房名称必填'}, status=400)
    if DataCenter.objects.filter(name=name).exists():
        return JsonResponse(
            {'ok': False, 'error': f'机房 "{name}" 已存在'}, status=400)

    try:
        dc = DataCenter.objects.create(
            name=name,
            code=(body.get('code') or '').strip(),
            location=(body.get('location') or '').strip(),
            floor=(body.get('floor') or '').strip(),
            area_sqm=body.get('area_sqm') or None,
            rows=_safe_int(body.get('rows'), default=4, lo=1, hi=100),
            cols=_safe_int(body.get('cols'), default=6, lo=1, hi=100),
            contact=(body.get('contact') or '').strip(),
            phone=(body.get('phone') or '').strip(),
            status=(body.get('status') or 'active').strip(),
            description=(body.get('description') or '').strip(),
        )
    except IntegrityError:
        return JsonResponse(
            {'ok': False, 'error': f'机房 "{name}" 已存在'},
            status=400
        )
    except (ValueError, TypeError) as e:
        return JsonResponse({'ok': False, 'error': f'参数错误：{e}'}, status=400)


@csrf_exempt
@require_http_methods(['POST'])
def api_datacenter_update(request, dc_id):
    from .common import _safe_int
    try:
        dc = DataCenter.objects.get(id=dc_id)
    except DataCenter.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '机房不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    if 'name' in body and body['name']:
        dc.name = body['name'].strip()
    if 'code' in body:        dc.code = (body['code'] or '').strip()
    if 'location' in body:    dc.location = (body['location'] or '').strip()
    if 'floor' in body:       dc.floor = (body['floor'] or '').strip()
    if 'area_sqm' in body:    dc.area_sqm = body['area_sqm'] or None
    if 'rows' in body:
        v = _safe_int(body['rows'], default=None, lo=1, hi=100)
        if v is None:
            return JsonResponse({'ok': False, 'error': '行数应为 1~100 的整数'}, status=400)
        dc.rows = v
    if 'cols' in body:
        v = _safe_int(body['cols'], default=None, lo=1, hi=100)
        if v is None:
            return JsonResponse({'ok': False, 'error': '列数应为 1~100 的整数'}, status=400)
        dc.cols = v
    if 'contact' in body:     dc.contact = (body['contact'] or '').strip()
    if 'phone' in body:       dc.phone = (body['phone'] or '').strip()
    if 'status' in body:      dc.status = body['status']
    if 'description' in body: dc.description = (body['description'] or '').strip()
    dc.save()

    return JsonResponse({'ok': True, 'datacenter': dc.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_datacenter_delete(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的机房'}, status=400)

    dcs = DataCenter.objects.filter(id__in=ids)
    Device.objects.filter(rack__datacenter__in=dcs).update(
        rack=None, start_u=None
    )

    deleted, _ = dcs.delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


@require_http_methods(['GET'])
def api_datacenter_detail(request, dc_id):
    try:
        dc = DataCenter.objects.get(id=dc_id)
    except DataCenter.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '机房不存在'}, status=404)

    racks = list(dc.racks.all())

    matrix = [[None] * dc.cols for _ in range(dc.rows)]
    for r in racks:
        if 0 <= r.row_index < dc.rows and 0 <= r.col_index < dc.cols:
            matrix[r.row_index][r.col_index] = r.to_dict()

    return JsonResponse({
        'ok': True,
        'datacenter': dc.to_dict(),
        'racks': [r.to_dict() for r in racks],
        'matrix': matrix,
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_rack_add(request):
    from .common import _safe_int
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    dc_id = body.get('datacenter_id')
    name = (body.get('name') or '').strip()

    if not dc_id or not name:
        return JsonResponse({'ok': False, 'error': '机房和机柜编号必填'}, status=400)

    try:
        dc = DataCenter.objects.get(id=dc_id)
    except DataCenter.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '机房不存在'}, status=404)

    if Rack.objects.filter(datacenter=dc, name=name).exists():
        return JsonResponse(
            {'ok': False, 'error': f'机柜 "{name}" 已存在'}, status=400)

    try:
        row = int(body.get('row') or 0)
        col = int(body.get('col') or 0)
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': '行号/列号必须是整数'}, status=400)

    if not (0 <= row < dc.rows):
        return JsonResponse(
            {'ok': False, 'error': f'行号超出范围（有效值 0 ~ {dc.rows - 1}，对应第 1 ~ {dc.rows} 行）'},
            status=400,
        )
    if not (0 <= col < dc.cols):
        return JsonResponse(
            {'ok': False, 'error': f'列号超出范围（有效值 0 ~ {dc.cols - 1}，对应第 1 ~ {dc.cols} 列）'},
            status=400,
        )

    conflict = Rack.objects.filter(
        datacenter=dc, row_index=row, col_index=col
    ).first()
    if conflict:
        return JsonResponse({
            'ok': False,
            'error': f'位置 (第{row + 1}行, 第{col + 1}列) '
                     f'已被机柜「{conflict.name}」占用，请换一个位置',
        }, status=400)

    total_u = _safe_int(body.get('total_u'), default=42, lo=1, hi=100)
    if total_u is None:
        return JsonResponse({'ok': False, 'error': '总 U 数应为 1~100 的整数'}, status=400)

    try:
        rack = Rack.objects.create(
            datacenter=dc,
            name=name,
            row_index=row,
            col_index=col,
            total_u=total_u,
            power_kw=body.get('power_kw') or None,
            status=(body.get('status') or 'active').strip(),
            description=(body.get('description') or '').strip(),
        )
    except IntegrityError:
        return JsonResponse({
            'ok': False,
            'error': f'机柜名 "{name}" 或位置 (第{row + 1}行, 第{col + 1}列) '
                     f'已被占用（可能刚被其他用户创建）',
        }, status=400)

    return JsonResponse({'ok': True, 'rack': rack.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_rack_update(request, rack_id):
    from .common import _safe_int
    try:
        rack = Rack.objects.get(id=rack_id)
    except Rack.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '机柜不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    dc = rack.datacenter

    if 'row' in body or 'col' in body:
        try:
            new_row = int(body.get('row', rack.row_index))
            new_col = int(body.get('col', rack.col_index))
        except (ValueError, TypeError):
            return JsonResponse({'ok': False, 'error': '行列必须是整数'}, status=400)

        if not (0 <= new_row < dc.rows):
            return JsonResponse(
                {'ok': False, 'error': f'行号超出范围（0~{dc.rows - 1}）'},
                status=400,
            )
        if not (0 <= new_col < dc.cols):
            return JsonResponse(
                {'ok': False, 'error': f'列号超出范围（0~{dc.cols - 1}）'},
                status=400,
            )

        conflict = Rack.objects.filter(
            datacenter=dc, row_index=new_row, col_index=new_col
        ).exclude(id=rack.id).first()
        if conflict:
            return JsonResponse({
                'ok': False,
                'error': f'位置 (第{new_row + 1}行, 第{new_col + 1}列) '
                         f'已被机柜「{conflict.name}」占用',
            }, status=400)

        rack.row_index = new_row
        rack.col_index = new_col

    if 'name' in body and body['name']:
        rack.name = body['name'].strip()
    if 'total_u' in body:
        v = _safe_int(body['total_u'], default=None, lo=1, hi=100)
        if v is None:
            return JsonResponse({'ok': False, 'error': '总 U 数应为 1~100 的整数'}, status=400)
        rack.total_u = v
    if 'power_kw' in body:
        rack.power_kw = body['power_kw'] or None
    if 'status' in body:
        rack.status = body['status']
    if 'description' in body:
        rack.description = (body['description'] or '').strip()

    rack.save()
    return JsonResponse({'ok': True, 'rack': rack.to_dict()})


@require_http_methods(['GET'])
def api_rack_detail(request, rack_id):
    """
    GET /api/racks/<id>/

    返回：
        { rack, slots }
    """
    try:
        rack = Rack.objects.get(id=rack_id)
    except Rack.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '机柜不存在'}, status=404)

    slots = []
    devices = list(rack.devices.all().order_by('-start_u'))
    occupied = {}
    for d in devices:
        if d.start_u is None:
            continue
        for u in range(d.start_u, d.start_u + (d.height_u or 1)):
            occupied[u] = d

    for u in range(rack.total_u, 0, -1):
        dev = occupied.get(u)
        if dev is None:
            slots.append({'u': u, 'device': None})
        else:
            slots.append({
                'u': u,
                'device': {
                    'id': dev.id,
                    'name': dev.name,
                    'type': dev.device_category,
                    'vendor': dev.vendor,
                    'model': dev.model,
                    'asset_code': dev.asset_code,
                    'owner': dev.owner,
                    'start_u': dev.start_u,
                    'height_u': dev.height_u or 1,
                    'is_start': (u == dev.start_u),
                },
            })

    return JsonResponse({
        'ok': True,
        'rack': rack.to_dict(),
        'slots': slots,
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_rack_delete(request):
    """POST /api/racks/delete/ —— 批量删除机柜。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的机柜'}, status=400)

    deleted, _ = Rack.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


@require_http_methods(['GET'])
def api_asset_list(request):
    """
    GET /api/assets/

    参数：
        datacenter, rack, type, vendor, lifecycle, owner, managed, q
        sort, order, page, size
    """
    from .common import _apply_device_sort
    qs = Device.objects.select_related('rack__datacenter')

    dc_id = request.GET.get('datacenter')
    rack_id = request.GET.get('rack')
    dtype = request.GET.get('type')
    vendor = request.GET.get('vendor')
    life = request.GET.get('lifecycle')
    owner = request.GET.get('owner')
    managed = request.GET.get('managed')
    kw = (request.GET.get('q') or '').strip()

    if dc_id:    qs = qs.filter(rack__datacenter_id=dc_id)
    if rack_id:  qs = qs.filter(rack_id=rack_id)
    if dtype:    qs = qs.filter(device_category=dtype)
    if vendor:   qs = qs.filter(vendor=vendor)
    if life:     qs = qs.filter(lifecycle=life)
    if owner:    qs = qs.filter(owner__icontains=owner)

    if managed == '1':
        qs = qs.filter(is_managed=True)
    elif managed == '0':
        qs = qs.filter(is_managed=False)

    if kw:
        qs = qs.filter(
            Q(asset_code__icontains=kw) |
            Q(name__icontains=kw) |
            Q(ip_address__icontains=kw) |
            Q(serial_number__icontains=kw)
        )

    sort_field = (request.GET.get('sort') or 'ip').strip()
    order = (request.GET.get('order') or 'asc').strip().lower()
    if order not in ('asc', 'desc'):
        order = 'asc'

    items_all = _apply_device_sort(qs, sort_field, order)
    total = len(items_all)

    try:
        page = max(1, int(request.GET.get('page') or 1))
        size = min(100, max(1, int(request.GET.get('size') or 20)))
    except (TypeError, ValueError):
        page, size = 1, 20

    start = (page - 1) * size
    items = items_all[start:start + size]

    result = []
    for d in items:
        rack = d.rack
        result.append({
            'id': d.id,
            'name': d.name,
            'ip': d.ip_address or '',
            'type': d.device_category,
            'vendor': d.vendor or '',
            'model': d.model or '',
            'serial': d.serial_number or '',
            'asset_code': d.asset_code or '',
            'owner': d.owner or '',
            'department': d.department or '',
            'lifecycle': d.lifecycle,
            'lifecycleLabel': d.get_lifecycle_display(),
            'purchase_date': (d.purchase_date.strftime('%Y-%m-%d')
                              if d.purchase_date else ''),
            'warranty_until': (d.warranty_until.strftime('%Y-%m-%d')
                               if d.warranty_until else ''),
            'price': float(d.price) if d.price is not None else None,
            'supplier': d.supplier or '',
            'rackId': rack.id if rack else None,
            'rackName': rack.name if rack else '',
            'dcName': rack.datacenter.name if rack else '',
            'startU': d.start_u,
            'heightU': d.height_u or 1,
            'is_managed': d.is_managed,
        })

    return JsonResponse({
        'ok': True,
        'total': total,
        'page': page,
        'size': size,
        'items': result,
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_asset_update(request, device_id):
    """POST /api/assets/<id>/update/ —— 更新台账扩展字段。"""
    try:
        d = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    def _str(key, cur=''):
        return (body[key] or '').strip() if key in body else cur

    d.asset_code = _str('asset_code', d.asset_code)
    d.owner = _str('owner', d.owner)
    d.department = _str('department', d.department)
    d.supplier = _str('supplier', d.supplier)

    if 'lifecycle' in body and body['lifecycle']:
        valid = [c[0] for c in Device.LIFECYCLE]
        if body['lifecycle'] in valid:
            d.lifecycle = body['lifecycle']

    if 'purchase_date' in body:
        d.purchase_date = body['purchase_date'] or None
    if 'warranty_until' in body:
        d.warranty_until = body['warranty_until'] or None
    if 'price' in body:
        v = body['price']
        if v in ('', None):
            d.price = None
        else:
            try:
                d.price = Decimal(str(v))
            except (InvalidOperation, ValueError):
                return JsonResponse({'ok': False, 'error': '价格格式无效'}, status=400)

    d.save()
    return JsonResponse({'ok': True})


@csrf_exempt
@require_http_methods(['POST'])
def api_asset_assign(request, device_id):
    """POST /api/assets/<id>/assign/ —— 将设备分配到机柜的指定 U 位。"""
    try:
        d = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    rack_id = body.get('rack_id')
    start_u = body.get('start_u')
    height_u = int(body.get('height_u') or 1)

    if not rack_id or start_u is None:
        return JsonResponse({'ok': False, 'error': '缺少 rack_id 或 start_u'}, status=400)

    try:
        rack = Rack.objects.get(id=rack_id)
    except Rack.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '机柜不存在'}, status=404)

    start_u = int(start_u)
    end_u = start_u + height_u - 1
    if start_u < 1 or end_u > rack.total_u:
        return JsonResponse({'ok': False, 'error': 'U 位超出机柜范围'}, status=400)

    for other in rack.devices.exclude(id=d.id):
        if other.start_u is None:
            continue
        o_start = other.start_u
        o_end = o_start + (other.height_u or 1) - 1
        if not (end_u < o_start or start_u > o_end):
            return JsonResponse({
                'ok': False,
                'error': f'U 位冲突：{other.name} 占用了 U{o_start}~U{o_end}',
            }, status=400)

    d.rack = rack
    d.start_u = start_u
    d.height_u = height_u
    d.save()
    return JsonResponse({'ok': True})


@csrf_exempt
@require_http_methods(['POST'])
def api_asset_unassign(request, device_id):
    """POST /api/assets/<id>/unassign/ —— 解除设备与机柜的绑定。"""
    try:
        d = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    d.rack = None
    d.start_u = None
    d.save()
    return JsonResponse({'ok': True})


@csrf_exempt
@require_http_methods(['POST'])
def api_asset_create(request):
    """POST /api/assets/create/ —— 手动创建台账设备。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    name = (body.get('name') or '').strip()
    if not name:
        return JsonResponse({'ok': False, 'error': '设备名称必填'}, status=400)

    category = (body.get('device_category') or 'switch').strip() or 'switch'

    d = Device(
        name=name,
        ip_address=None,
        device_category=category,
        username='',
        password_enc='',
        port=22,
        is_managed=False,
        vendor=(body.get('vendor') or '').strip(),
        model=(body.get('model') or '').strip(),
        serial_number=(body.get('serial_number') or '').strip(),
        asset_code=(body.get('asset_code') or '').strip(),
        owner=(body.get('owner') or '').strip(),
        department=(body.get('department') or '').strip(),
        supplier=(body.get('supplier') or '').strip(),
        lifecycle=(body.get('lifecycle') or 'in_use').strip(),
    )

    for f in ('purchase_date', 'warranty_until'):
        v = body.get(f)
        if v:
            setattr(d, f, v)
    if body.get('price') not in (None, ''):
        try:
            d.price = Decimal(str(body['price']))
        except (InvalidOperation, ValueError):
            return JsonResponse({'ok': False, 'error': '价格格式无效'}, status=400)

    if body.get('rack_id'):
        try:
            d.rack = Rack.objects.get(id=body['rack_id'])
            d.start_u = int(body.get('start_u') or 1)
            d.height_u = int(body.get('height_u') or 1)
        except (Rack.DoesNotExist, ValueError, TypeError):
            pass

    d.save()
    return JsonResponse({'ok': True, 'id': d.id})


@csrf_exempt
@require_http_methods(['POST'])
def api_asset_delete(request, device_id):
    """POST /api/assets/<id>/delete/ —— 删除台账设备（仅未纳管）。"""
    try:
        d = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    if d.is_managed:
        return JsonResponse(
            {'ok': False, 'error': '已纳管设备请到「设备列表」删除'},
            status=400,
        )

    d.delete()
    return JsonResponse({'ok': True})
