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
def api_device_list(request):
    from .common import _apply_device_sort, _managed_devices, device_to_dict
    include_all = request.GET.get('all') == '1'
    sort_field = (request.GET.get('sort') or 'ip').strip()
    order = (request.GET.get('order') or 'asc').strip().lower()
    if order not in ('asc', 'desc'):
        order = 'asc'

    qs = Device.objects.all() if include_all else _managed_devices()
    items_all = _apply_device_sort(qs, sort_field, order)
    total = len(items_all)

    try:
        page = max(1, int(request.GET.get('page') or 1))
        size = min(1000, max(1, int(request.GET.get('size') or 20)))
    except (TypeError, ValueError):
        page, size = 1, 20

    start = (page - 1) * size
    items = items_all[start:start + size]

    return JsonResponse({
        'ok': True,
        'total': total,
        'page': page,
        'size': size,
        'devices': [device_to_dict(d) for d in items],
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_device_add(request):
    from .common import _guess_device_category, device_to_dict
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ip = (body.get('ip') or '').strip()
    category = (body.get('device_category') or '').strip()
    username = (body.get('username') or '').strip()
    password = body.get('password') or ''
    port_raw = body.get('port')
    port_str = str(port_raw).strip() if port_raw not in (None, '') else '22'
    device_type = (body.get('device_type') or '').strip()

    if not all([ip, username, password, port_str]):
        return JsonResponse({'ok': False, 'error': 'IP、用户名、密码、端口均为必填'}, status=400)

    valid_categories = [c[0] for c in Device.DEVICE_CATEGORIES]
    if category and category != 'auto' and category not in valid_categories:
        return JsonResponse({'ok': False, 'error': '设备类型无效'}, status=400)

    try:
        port = int(port_str)
        if not (1 <= port <= 65535):
            raise ValueError
    except ValueError:
        return JsonResponse({'ok': False, 'error': '端口号无效'}, status=400)

    if Device.objects.filter(ip_address=ip).exists():
        return JsonResponse({'ok': False, 'error': f'IP {ip} 已存在'}, status=400)

    try:
        info = collect_device_info(
            ip, username, password, port,
            device_type=device_type or None,
            with_lldp=True,
            with_metrics=False,
        )
    except Exception as e:
        code, msg = classify_connect_error(e)
        return JsonResponse({'ok': False, 'error': msg, 'code': code}, status=400)

    if category == 'auto' or not category:
        category = _guess_device_category(info)

    name = info.get('hostname') or f'device-{ip.split(".")[-1]}'
    metrics = info.get('metrics') or {}

    device = Device(
        name=name,
        ip_address=ip,
        device_category=category,
        username=username,
        port=port,
        is_managed=True,
        netmiko_type=info.get('netmiko_type', ''),
        vendor=info.get('vendor', ''),
        model=info.get('model', ''),
        serial_number=info.get('serial', ''),
        os_type=info.get('os_type', ''),
        os_version=info.get('os_version', ''),
        cpu_usage=metrics.get('cpu'),
        mem_usage=metrics.get('mem'),
        temperature=metrics.get('temp'),
        fan_status=metrics.get('fan', '') or '',
        power_status=metrics.get('power', '') or '',
        uptime=metrics.get('uptime', '') or '',
        monitor_updated=timezone.now(),
    )
    device.password = password
    try:
        device.save()
    except IntegrityError:
        return JsonResponse(
            {'ok': False, 'error': f'IP {ip} 已存在（可能刚被其他用户添加）'},
            status=400,
        )

    return JsonResponse({'ok': True, 'device': device_to_dict(device)})


@csrf_exempt
@require_http_methods(['POST'])
def api_device_update(request, device_id):
    """
    POST /api/devices/<id>/update/

    编辑设备信息。**不允许修改 IP 地址**，只能修改：
        - 设备类型 device_category
        - 用户名 username
        - 密码 password
        - 端口 port

    密码规则：
        - 前端传了非空 password → 更新密码
        - 前端 password 为空或未传 → 保持原密码不变

    请求体：
        {
            device_category: 'router' | 'switch' | ...,
            username: 'admin',
            password: 'xxxx',      // 可选，为空表示不修改
            port: 22
        }

    返回：
        { ok: True, device: {...} }
    """
    from .common import device_to_dict
    try:
        device = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    category = (body.get('device_category') or '').strip()
    username = (body.get('username') or '').strip()
    password = body.get('password') or ''
    port_str = str(body.get('port') or '22').strip()
    new_ip = (body.get('ip') or '').strip()

    if not all([category, username, port_str]):
        return JsonResponse({'ok': False, 'error': '必填字段不能为空'}, status=400)

    if new_ip and new_ip != device.ip_address:
        if Device.objects.filter(ip_address=new_ip).exclude(id=device.id).exists():
            return JsonResponse({'ok': False, 'error': f'IP {new_ip} 已被其他设备占用'}, status=400)

    valid_categories = [c[0] for c in Device.DEVICE_CATEGORIES]
    if category not in valid_categories:
        return JsonResponse({'ok': False, 'error': '设备类型无效'}, status=400)

    try:
        port = int(port_str)
        if not (1 <= port <= 65535):
            raise ValueError
    except ValueError:
        return JsonResponse({'ok': False, 'error': '端口号无效'}, status=400)

    device.device_category = category
    device.username = username
    device.port = port

    update_fields = ['device_category', 'username', 'port']

    if new_ip and new_ip != device.ip_address:
        device.ip_address = new_ip
        update_fields.append('ip_address')

    if password:
        device.password = password
        update_fields.append('password_enc')

    device.save(update_fields=update_fields)

    return JsonResponse({'ok': True, 'device': device_to_dict(device)})


@csrf_exempt
@require_http_methods(['POST'])
def api_device_delete(request):
    from .backup import _delete_backup_file
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的设备'}, status=400)

    devices = Device.objects.filter(id__in=ids)
    for b in BackupRecord.objects.filter(device__in=devices):
        _delete_backup_file(b)
    deleted, _ = devices.delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


@csrf_exempt
@require_http_methods(['POST'])
def api_device_collect(request, device_id):
    from .common import device_to_dict
    try:
        device = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    try:
        info = collect_device_info(
            device.ip_address,
            device.username,
            device.password,
            device.port,
            device_type=device.netmiko_type or None,
            with_lldp=True,
            with_metrics=True,
        )
    except Exception as e:
        code, msg = classify_connect_error(e)
        return JsonResponse({'ok': False, 'error': msg, 'code': code}, status=400)

    if info.get('hostname'):
        device.name = info['hostname']
    device.vendor = info.get('vendor') or device.vendor
    device.model = info.get('model') or device.model
    device.serial_number = info.get('serial') or device.serial_number
    device.os_type = info.get('os_type') or device.os_type
    device.os_version = info.get('os_version') or device.os_version
    device.netmiko_type = info.get('netmiko_type') or device.netmiko_type

    metrics = info.get('metrics') or {}
    if metrics:
        device.cpu_usage = metrics.get('cpu')
        device.mem_usage = metrics.get('mem')
        device.temperature = metrics.get('temp')
        device.fan_status = metrics.get('fan', '') or ''
        device.power_status = metrics.get('power', '') or ''
        device.uptime = metrics.get('uptime', '') or ''
        device.monitor_updated = timezone.now()

    device.save()
    return JsonResponse({'ok': True, 'device': device_to_dict(device)})


@csrf_exempt
@require_http_methods(['POST'])
def api_device_scan(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    targets = (body.get('targets') or '').strip()

    try:
        port = int(body.get('port') or 22)
        concurrency = int(body.get('concurrency') or 50)
        timeout = float(body.get('timeout') or 1.0)
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': '参数类型错误'}, status=400)

    if not targets:
        return JsonResponse({'ok': False, 'error': '请输入扫描目标'}, status=400)
    if not (1 <= port <= 65535):
        return JsonResponse({'ok': False, 'error': '端口号无效'}, status=400)
    if not (1 <= concurrency <= 200):
        concurrency = 50
    if not (0.1 <= timeout <= 10.0):
        timeout = 1.0

    try:
        ips = _expand_targets(targets)
    except ValueError as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)

    if len(ips) == 0:
        return JsonResponse({'ok': False, 'error': '未解析出任何 IP'}, status=400)

    if len(ips) > 1024:
        return JsonResponse({
            'ok': False,
            'error': f'目标数量过多（{len(ips)}），最多支持 1024 个',
        }, status=400)

    results = []
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futures = {ex.submit(_check_port, ip, port, timeout): ip for ip in ips}
        for f in as_completed(futures):
            try:
                ip, is_open = f.result()
                if is_open:
                    results.append({'ip': ip, 'port': port})
            except Exception:
                pass

    results.sort(key=lambda x: ipaddress.IPv4Address(x['ip']))

    return JsonResponse({
        'ok': True,
        'scanned': len(ips),
        'found': len(results),
        'results': results,
    })


def _expand_targets(targets_str):
    result = []
    parts = [p.strip() for p in targets_str.split(',') if p.strip()]

    for p in parts:
        try:
            net = ipaddress.ip_network(p, strict=False)
            if net.version != 4:
                raise ValueError(f'暂不支持 IPv6：{p}')
            if net.num_addresses > 1024:
                raise ValueError(
                    f'网段太大（{net.num_addresses} 个地址），最多支持 1024 个'
                )
            hosts = list(net.hosts())
            if not hosts:
                hosts = [net.network_address]
            result.extend(str(ip) for ip in hosts)
            continue
        except ValueError as e:
            if '网段太大' in str(e):
                raise

        m = re.match(r'^(\d+\.\d+\.\d+\.)(\d+)-(\d+)$', p)
        if m:
            prefix = m.group(1)
            start, end = int(m.group(2)), int(m.group(3))
            if start > end:
                raise ValueError(f'区间无效：{p}')
            if not (0 <= start <= 255 and 0 <= end <= 255):
                raise ValueError(f'区间无效：{p}（每段必须在 0~255 之间）')
            if end - start + 1 > 1024:
                raise ValueError(f'区间太大：{p}')
            result.extend(prefix + str(i) for i in range(start, end + 1))
            continue

        m = re.match(r'^(\d+\.\d+\.\d+\.\d+)-(\d+\.\d+\.\d+\.\d+)$', p)
        if m:
            try:
                start = int(ipaddress.IPv4Address(m.group(1)))
                end = int(ipaddress.IPv4Address(m.group(2)))
            except ValueError:
                raise ValueError(f'区间无效：{p}')
            if start > end or end - start + 1 > 1024:
                raise ValueError(f'区间无效或太大：{p}')
            result.extend(str(ipaddress.IPv4Address(i))
                          for i in range(start, end + 1))
            continue

        try:
            ipaddress.IPv4Address(p)
            result.append(p)
            continue
        except ValueError:
            raise ValueError(f'无法解析：{p}')

    return list(dict.fromkeys(result))


def _check_port(ip, port, timeout=1.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((ip, port))
        return ip, True
    except Exception:
        return ip, False
    finally:
        try:
            s.close()
        except Exception:
            pass


@require_http_methods(['GET'])
def api_device_status_list(request):
    """
    GET /api/devices/status/

    只返回 id / status，用于前端轮询，不触发后台刷新。
    """
    from .common import _compute_device_status, _managed_devices
    qs = _managed_devices().order_by('id')

    result = []
    for d in qs:
        status, _ = _compute_device_status(d)
        result.append({'id': d.id, 'status': status})

    return JsonResponse({'ok': True, 'devices': result})


def api_device_status_stream(request):
    from .common import _compute_device_status, _managed_devices
    def event_stream():
        try:
            while True:
                try:
                    qs = _managed_devices().order_by('id')
                    devices = [{'id': d.id, 'status': _compute_device_status(d)[0]} for d in qs]
                    yield f"data: {json.dumps({'ok': True, 'devices': devices})}\n\n"
                except Exception as e:
                    yield f"data: {json.dumps({'ok': False, 'error': str(e)})}\n\n"

                time.sleep(5)

        except GeneratorExit:
            pass
        except Exception as e:
            print(f"[SSE] 推送异常: {e}")
        finally:
            connection.close()

    response = StreamingHttpResponse(event_stream(), content_type='text/event-stream')
    response['Cache-Control'] = 'no-cache'
    response['X-Accel-Buffering'] = 'no'
    return response


@require_http_methods(['GET'])
def api_device_detail(request, device_id):
    from .common import _compute_device_status
    try:
        d = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    status, updated = _compute_device_status(d)

    device_info = {
        'id': d.id,
        'name': d.name,
        'ip': d.ip_address or '',
        'type': d.device_category,
        'vendor': d.vendor or '',
        'model': d.model or '',
        'serial': d.serial_number or '',
        'os': d.os_type or '',
        'version': d.os_version or '',
        'uptime': d.uptime or '',
        'status': status,
        'monitor_updated': updated,
        'is_managed': d.is_managed,
    }

    metrics = {
        'cpu': d.cpu_usage,
        'mem': d.mem_usage,
        'temp': d.temperature,
        'fan': d.fan_status or '',
        'power': d.power_status or '',
    }

    ports_qs = (DevicePort.objects.filter(device=d)
                .select_related('peer_device')
                .order_by('name')[:30])
    ports = []
    for p in ports_qs:
        ports.append({
            'id': p.id,
            'name': p.name,
            'portType': p.port_type,
            'speed': p.speed,
            'status': p.status,
            'statusLabel': p.get_status_display(),
            'peerDeviceName': p.peer_device.name if p.peer_device else '',
            'peerPort': p.peer_port,
        })

    neighbors = []
    seen = set()
    for p in DevicePort.objects.filter(device=d).exclude(peer_device=None).select_related('peer_device'):
        key = (p.peer_device_id, p.peer_port)
        if key in seen:
            continue
        seen.add(key)
        neighbors.append({
            'peerDeviceId': p.peer_device_id,
            'peerDeviceName': p.peer_device.name,
            'peerDeviceIp': p.peer_device.ip_address or '',
            'localPort': p.name,
            'remotePort': p.peer_port,
        })
        if len(neighbors) >= 20:
            break

    return JsonResponse({
        'ok': True,
        'device': device_info,
        'metrics': metrics,
        'ports': ports,
        'neighbors': neighbors,
    })
