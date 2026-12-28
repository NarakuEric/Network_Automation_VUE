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
def api_subnet_list(request):
    qs = Subnet.objects.all()
    return JsonResponse({'ok': True, 'subnets': [s.to_dict() for s in qs]})


@csrf_exempt
@require_http_methods(['POST'])
def api_subnet_add(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    cidr = (body.get('cidr') or '').strip()
    if not cidr:
        return JsonResponse({'ok': False, 'error': '网段必填'}, status=400)

    try:
        ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return JsonResponse({'ok': False, 'error': f'无效的网段：{cidr}'}, status=400)

    if Subnet.objects.filter(cidr=cidr).exists():
        return JsonResponse(
            {'ok': False, 'error': f'网段 {cidr} 已存在'}, status=400)

    try:
        s = Subnet.objects.create(
            cidr=cidr,
            name=(body.get('name') or '').strip(),
            vlan=(body.get('vlan') or '').strip(),
            gateway=(body.get('gateway') or '').strip(),
            location=(body.get('location') or '').strip(),
            description=(body.get('description') or '').strip(),
        )
    except IntegrityError:
        return JsonResponse(
            {'ok': False, 'error': f'网段 {cidr} 已存在'}, status=400)

    return JsonResponse({'ok': True, 'subnet': s.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_subnet_update(request, subnet_id):
    """POST /api/subnets/<id>/update/ —— 更新网段。"""
    try:
        s = Subnet.objects.get(id=subnet_id)
    except Subnet.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '网段不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    for f in ('name', 'vlan', 'gateway', 'location', 'description'):
        if f in body:
            setattr(s, f, (body[f] or '').strip())

    if 'cidr' in body and body['cidr']:
        new_cidr = body['cidr'].strip()
        try:
            net = ipaddress.ip_network(new_cidr, strict=False)
            if new_cidr != s.cidr and Subnet.objects.filter(cidr=new_cidr).exists():
                return JsonResponse(
                    {'ok': False, 'error': '该网段已存在'}, status=400)

            for rec in IPRecord.objects.filter(subnet=s):
                try:
                    if ipaddress.ip_address(rec.ip) not in net:
                        return JsonResponse({
                            'ok': False,
                            'error': f'已有 IP {rec.ip} 不在新网段 {new_cidr} 内，请先清理该 IP',
                        }, status=400)
                except ValueError:
                    pass

            s.cidr = new_cidr
        except ValueError:
            return JsonResponse({'ok': False, 'error': '无效的网段'}, status=400)

    s.save()
    return JsonResponse({'ok': True, 'subnet': s.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_subnet_delete(request):
    """POST /api/subnets/delete/ —— 批量删除网段。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定网段'}, status=400)

    deleted, _ = Subnet.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


@require_http_methods(['GET'])
def api_ip_list(request):
    qs = IPRecord.objects.all()

    subnet_id = request.GET.get('subnet')
    status = request.GET.get('status')
    kw = (request.GET.get('q') or '').strip()
    device_id = request.GET.get('device')

    if subnet_id: qs = qs.filter(subnet_id=subnet_id)
    if status:    qs = qs.filter(status=status)
    if device_id: qs = qs.filter(device_id=device_id)
    if kw:
        qs = qs.filter(
            Q(ip__icontains=kw) |
            Q(hostname__icontains=kw) |
            Q(mac__icontains=kw) |
            Q(user__icontains=kw) |
            Q(description__icontains=kw)
        )

    items_all = list(qs)

    def _ip_sort_key_record(r):
        try:
            ip_obj = ipaddress.ip_address(r.ip)
            return (ip_obj.version, int(ip_obj))
        except (ValueError, TypeError):
            return (99, 0)

    items_all.sort(key=_ip_sort_key_record)
    total = len(items_all)

    try:
        page = max(1, int(request.GET.get('page') or 1))
        size = min(1000, max(1, int(request.GET.get('size') or 100)))
    except (TypeError, ValueError):
        page, size = 1, 100

    start = (page - 1) * size
    items = items_all[start:start + size]

    return JsonResponse({
        'ok': True,
        'total': total,
        'page': page,
        'size': size,
        'items': [i.to_dict() for i in items],
    })


def _log_ip_change(rec, action, field='', old='', new='', note=''):
    """写入 IP 变更日志（失败静默忽略）。"""
    try:
        IPChangeLog.objects.create(
            ip_record=rec,
            action=action,
            field=field or '',
            old_value=str(old)[:255] if old else '',
            new_value=str(new)[:255] if new else '',
            note=note[:255] if note else '',
        )
    except Exception:
        pass


@csrf_exempt
@require_http_methods(['POST'])
def api_ip_add(request):
    """POST /api/ips/add/ —— 新增单条 IP 记录。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    subnet_id = body.get('subnet_id')
    ip = (body.get('ip') or '').strip()
    if not subnet_id or not ip:
        return JsonResponse({'ok': False, 'error': '网段和 IP 必填'}, status=400)

    status = (body.get('status') or 'used').strip()
    if status not in VALID_IP_STATUS:
        return JsonResponse({'ok': False, 'error': 'IP 状态无效'}, status=400)

    try:
        subnet = Subnet.objects.get(id=subnet_id)
    except Subnet.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '网段不存在'}, status=404)

    try:
        if ipaddress.ip_address(ip) not in ipaddress.ip_network(subnet.cidr, strict=False):
            return JsonResponse({'ok': False, 'error': f'IP {ip} 不在网段 {subnet.cidr} 内'}, status=400)
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'IP 或网段格式错误'}, status=400)

    if IPRecord.objects.filter(ip=ip).exists():
        return JsonResponse({'ok': False, 'error': f'IP {ip} 已存在'}, status=400)

    device = None
    if body.get('device_id'):
        try:
            device = Device.objects.get(id=body['device_id'])
        except Device.DoesNotExist:
            pass

    try:
        rec = IPRecord.objects.create(
            subnet=subnet,
            ip=ip,
            status=status,
            device=device,
            mac=(body.get('mac') or '').strip(),
            hostname=(body.get('hostname') or '').strip(),
            user=(body.get('user') or '').strip(),
            description=(body.get('description') or '').strip(),
        )
    except IntegrityError:
        return JsonResponse({'ok': False, 'error': f'IP {ip} 已存在'}, status=400)
    _log_ip_change(rec, 'create', note=f'新增 IP 状态：{rec.get_status_display()}')
    return JsonResponse({'ok': True, 'ip': rec.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_ip_update(request, ip_id):
    """POST /api/ips/<id>/update/ —— 更新 IP 记录（自动记录变更日志）。"""
    try:
        rec = IPRecord.objects.get(id=ip_id)
    except IPRecord.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'IP 记录不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    changes = []
    if 'status' in body and body['status'] != rec.status:
        changes.append(('status', rec.status, body['status']))
    if 'hostname' in body and (body['hostname'] or '').strip() != rec.hostname:
        changes.append(('hostname', rec.hostname, (body['hostname'] or '').strip()))
    if 'mac' in body and (body['mac'] or '').strip() != rec.mac:
        changes.append(('mac', rec.mac, (body['mac'] or '').strip()))
    if 'user' in body and (body['user'] or '').strip() != rec.user:
        changes.append(('user', rec.user, (body['user'] or '').strip()))

    if 'status' in body:
        s = (body['status'] or '').strip()
        if s not in VALID_IP_STATUS:
            return JsonResponse({'ok': False, 'error': 'IP状态无效'}, status=400)
        rec.status = s
    if 'mac' in body:         rec.mac = (body['mac'] or '').strip()
    if 'hostname' in body:    rec.hostname = (body['hostname'] or '').strip()
    if 'user' in body:        rec.user = (body['user'] or '').strip()
    if 'description' in body: rec.description = (body['description'] or '').strip()

    if 'device_id' in body:
        if body['device_id']:
            try:
                rec.device = Device.objects.get(id=body['device_id'])
            except Device.DoesNotExist:
                rec.device = None
        else:
            rec.device = None

    rec.save()
    for f, old, new in changes:
        _log_ip_change(rec, 'update', field=f, old=old, new=new)
    return JsonResponse({'ok': True, 'ip': rec.to_dict()})


@csrf_exempt
@require_http_methods(['POST'])
def api_ip_delete(request):
    """POST /api/ips/delete/ —— 批量删除 IP 记录。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定 IP 记录'}, status=400)

    deleted, _ = IPRecord.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})


@csrf_exempt
@require_http_methods(['POST'])
def api_ip_batch_add(request):
    """
    POST /api/ips/batch_add/

    请求体：
        { subnet_id, start_ip, end_ip, status, description }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    subnet_id = body.get('subnet_id')
    start_ip = (body.get('start_ip') or '').strip()
    end_ip = (body.get('end_ip') or '').strip()
    status = (body.get('status') or 'used').strip()

    if status not in VALID_IP_STATUS:
        return JsonResponse({'ok': False, 'error': f'状态无效：{status}'}, status=400)

    if not subnet_id or not start_ip or not end_ip:
        return JsonResponse({'ok': False, 'error': '缺少参数'}, status=400)

    try:
        subnet = Subnet.objects.get(id=subnet_id)
    except Subnet.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '网段不存在'}, status=404)

    try:
        start = int(ipaddress.IPv4Address(start_ip))
        end = int(ipaddress.IPv4Address(end_ip))
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'IP 格式无效'}, status=400)

    if start > end:
        return JsonResponse(
            {'ok': False, 'error': '起始 IP 不能大于结束 IP'}, status=400)
    if end - start + 1 > 1024:
        return JsonResponse(
            {'ok': False, 'error': '一次最多添加 1024 个 IP'}, status=400)

    desc = (body.get('description') or '').strip()
    created = 0
    skipped = 0
    first_rec = None
    for i in range(start, end + 1):
        ip_str = str(ipaddress.IPv4Address(i))
        if IPRecord.objects.filter(ip=ip_str).exists():
            skipped += 1
            continue
        rec = IPRecord.objects.create(
            subnet=subnet, ip=ip_str,
            status=status, description=desc,
        )
        if first_rec is None:
            first_rec = rec
        created += 1

    if first_rec is not None:
        _log_ip_change(
            first_rec, 'create',
            note=f'批量添加 {created} 个 IP（{start_ip} ~ {end_ip}）',
        )

    return JsonResponse({'ok': True, 'created': created, 'skipped': skipped})


@csrf_exempt
@require_http_methods(['POST'])
def api_ip_import(request):
    """
    POST /api/ips/import/

    请求体：
        { subnet_id, content }  content 为 CSV 文本
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    subnet_id = body.get('subnet_id')
    content = body.get('content') or ''
    if not subnet_id or not content.strip():
        return JsonResponse({'ok': False, 'error': '缺少参数'}, status=400)

    try:
        subnet = Subnet.objects.get(id=subnet_id)
    except Subnet.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '网段不存在'}, status=404)

    try:
        text = content.lstrip('\ufeff')
        reader = csv.DictReader(io.StringIO(text))
    except Exception as e:
        return JsonResponse({'ok': False, 'error': f'CSV 解析失败：{e}'}, status=400)

    valid_status = {'used', 'free', 'reserved', 'conflict'}
    created = 0
    updated = 0
    errors = []

    for idx, row in enumerate(reader, start=2):
        ip = (row.get('ip') or '').strip()
        if not ip:
            continue
        try:
            ipaddress.IPv4Address(ip)
        except ValueError:
            errors.append(f'第 {idx} 行：IP 格式错误 {ip}')
            continue

        status = (row.get('status') or 'used').strip().lower()
        if status not in valid_status:
            status = 'used'

        defaults = {
            'subnet': subnet,
            'status': status,
            'hostname': (row.get('hostname') or '').strip(),
            'mac': (row.get('mac') or '').strip(),
            'user': (row.get('user') or '').strip(),
            'description': (row.get('description') or '').strip(),
        }

        try:
            existing = IPRecord.objects.filter(ip=ip).first()
            if existing and existing.subnet_id != subnet.id:
                errors.append(
                    f'第 {idx} 行：IP {ip} 已属于网段 '
                    f'{existing.subnet.cidr}，跳过'
                )
                continue

            if existing:
                for k, v in defaults.items():
                    setattr(existing, k, v)
                existing.save()
                updated += 1
                _log_ip_change(existing, 'update', note='CSV 覆盖')
            else:
                rec = IPRecord.objects.create(ip=ip, **defaults)
                created += 1
                _log_ip_change(rec, 'create', note='CSV 导入')
        except Exception as e:
            errors.append(f'第 {idx} 行：{e}')

    return JsonResponse({
        'ok': True,
        'created': created,
        'updated': updated,
        'errors': errors[:20],
    })


@csrf_exempt
@require_http_methods(['POST'])
def api_ip_scan(request):
    """
    POST /api/ips/scan/

    请求体：
        { targets, port, concurrency, timeout, subnet_id }
    """
    from .devices import _check_port, _expand_targets
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    targets = (body.get('targets') or '').strip()
    if not targets:
        return JsonResponse({'ok': False, 'error': '请输入扫描目标'}, status=400)

    try:
        port = int(body.get('port') or 22)
        concurrency = int(body.get('concurrency') or 50)
        timeout = float(body.get('timeout') or 1.0)
    except (TypeError, ValueError):
        return JsonResponse({'ok': False, 'error': '参数类型错误'}, status=400)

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

    if not ips:
        return JsonResponse({'ok': False, 'error': '未解析出任何 IP'}, status=400)
    if len(ips) > 1024:
        return JsonResponse({
            'ok': False,
            'error': f'目标数量过多（{len(ips)}），最多 1024 个',
        }, status=400)

    alive = []
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futures = {ex.submit(_check_port, ip, port, timeout): ip for ip in ips}
        for f in as_completed(futures):
            try:
                ip, is_open = f.result()
                if is_open:
                    alive.append(ip)
            except Exception:
                pass

    alive.sort(key=lambda x: ipaddress.IPv4Address(x))

    created = 0
    updated = 0
    promoted = []
    conflicts = []
    subnet_id = body.get('subnet_id')

    if subnet_id:
        try:
            subnet = Subnet.objects.get(id=subnet_id)
            now = timezone.now()
            for ip in alive:
                rec = IPRecord.objects.filter(ip=ip).first()

                if rec is None:
                    rec = IPRecord.objects.create(
                        subnet=subnet, ip=ip,
                        status='used', last_seen=now,
                    )
                    _log_ip_change(rec, 'scan', note=f'扫描端口 {port} 发现')
                    created += 1
                    continue

                if rec.status == 'free':
                    rec.status = 'used'
                    rec.last_seen = now
                    rec.save()
                    _log_ip_change(
                        rec, 'scan',
                        field='status', old='空闲', new='已使用',
                        note=f'扫描端口 {port} 发现设备在线，自动占用',
                    )
                    promoted.append(ip)
                    updated += 1

                elif rec.status == 'reserved':
                    rec.last_seen = now
                    rec.save()
                    conflicts.append(ip)
                    updated += 1

                else:
                    rec.last_seen = now
                    rec.save()
                    updated += 1
        except Subnet.DoesNotExist:
            pass

    return JsonResponse({
        'ok': True,
        'scanned': len(ips),
        'found': len(alive),
        'port': port,
        'results': alive,
        'created': created,
        'updated': updated,
        'promoted': promoted,
        'conflicts': conflicts,
    })


@require_http_methods(['GET'])
def api_ip_logs(request):
    """GET /api/ips/logs/ —— 列出 IP 变更日志。"""
    ip_id = request.GET.get('ip_id')
    qs = IPChangeLog.objects.all()
    if ip_id:
        qs = qs.filter(ip_record_id=ip_id)
    qs = qs[:200]
    return JsonResponse({
        'ok': True,
        'logs': [{
            'id': log.id,
            'ip': log.ip_record.ip,
            'action': log.action,
            'field': log.field,
            'oldValue': log.old_value,
            'newValue': log.new_value,
            'note': log.note,
            'createdAt': _fmt_dt(log.created_at),
        } for log in qs],
    })
