import ipaddress
import json
import re
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
logger = logging.getLogger(__name__)
from django.db import IntegrityError, transaction
from django.db import connection
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.http import StreamingHttpResponse
from ..models import (
    Device, DevicePort, BackupRecord, IPRecord, _fmt_dt,
)
from .common import offload, _safe_text
from ..utils import (
    collect_device_info,
    classify_connect_error,
    invalidate_topology_cache,
    close_config_session,
    _CONFIG_SESSIONS,
    _SESSION_LOCK,
)
@require_http_methods(['GET'])
def api_device_list(request):
    from .common import _apply_device_sort, _managed_devices, device_to_dict
    include_all = request.GET.get('all') == '1'
    sort_field = (request.GET.get('sort') or 'ip').strip()
    order = (request.GET.get('order') or 'asc').strip().lower()
    if order not in ('asc', 'desc'):
        order = 'asc'

    qs = Device.objects.all() if include_all else _managed_devices()
    kw = (request.GET.get('q') or '').strip()
    if kw:
        from django.db.models import Q
        qs = qs.filter(
            Q(name__icontains=kw) | Q(ip_address__icontains=kw) |
            Q(vendor__icontains=kw) | Q(model__icontains=kw),
        )
    sim_filter = (request.GET.get('is_simulator') or '').strip().lower()
    if sim_filter in ('1', 'true', 'yes'):
        qs = qs.filter(is_simulator=True)
    elif sim_filter in ('0', 'false', 'no'):
        qs = qs.filter(is_simulator=False)
    items_all = _apply_device_sort(qs, sort_field, order)
    status_filter = (request.GET.get('status') or '').strip().lower()
    if status_filter in ('online', 'alarm', 'offline'):
        from .common import _compute_device_status
        items_all = [d for d in items_all if _compute_device_status(d)[0] == status_filter]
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


def _close_device_sessions(device_id):
    """设备删除或 IP 变更时释放遗留的 SSH 配置会话。"""
    with _SESSION_LOCK:
        sids = [
            sid for sid, s in _CONFIG_SESSIONS.items()
            if s.get('device_id') == device_id
        ]
    for sid in sids:
        close_config_session(sid)


def _sanitize_device_name(name):
    """约束设备名称，避免路径分隔符或控制字符进入备份文件名。"""
    clean = re.sub(r'[\\/:*?"<>|\r\n\t\x00-\x1f]', '_', str(name or '').strip())
    return clean.strip(' .')[:100] or 'device'


@require_http_methods(['POST'])
@offload
def api_device_add(request):
    from .common import detect_device_source, device_to_dict
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ip = _safe_text(body.get('ip'))
    category = _safe_text(body.get('device_category'))
    username = _safe_text(body.get('username'))
    password = body.get('password') or ''
    port_raw = body.get('port')
    port_str = str(port_raw).strip() if port_raw not in (None, '') else '22'
    device_type = _safe_text(body.get('device_type'))

    if not all([ip, username, password, port_str]):
        return JsonResponse({'ok': False, 'error': 'IP、用户名、密码、端口均为必填'}, status=400)

    try:
        ipaddress.ip_address(ip)
    except ValueError:
        return JsonResponse({'ok': False, 'error': '管理 IP 格式无效'}, status=400)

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
        from ..audit import log_operation
        log_operation('device', 'device_add', result='failure', device_ip=ip,
                      detail=msg, level='WARNING')
        return JsonResponse({'ok': False, 'error': msg, 'code': code}, status=400)

    detected_category, is_simulator, _ = detect_device_source(info)
    if category == 'auto' or not category:
        category = detected_category
    if category not in valid_categories:
        category = 'switch'

    name = _sanitize_device_name(info.get('hostname') or f'device-{ip.split(".")[-1]}')
    metrics = info.get('metrics') or {}

    device = Device(
        name=name,
        ip_address=ip,
        device_category=category,
        username=username,
        port=port,
        is_managed=True,
        is_simulator=is_simulator,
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
        with transaction.atomic():
            device.save()
    except IntegrityError:
        return JsonResponse(
            {'ok': False, 'error': f'IP {ip} 已存在（可能刚被其他用户添加）'},
            status=400,
        )
    invalidate_topology_cache()
    from ..audit import log_operation
    log_operation('device', 'device_add', device=device,
                  detail=f'识别类型 {category} / {info.get("vendor") or "未知厂商"}')

    return JsonResponse({'ok': True, 'device': device_to_dict(device)})


@require_http_methods(['POST'])
def api_device_update(request, device_id):
    """
    POST /api/devices/<id>/update/

    编辑设备信息，可修改 IP、设备类型、用户名、密码与端口。
    修改 IP 会在同一事务中同步端口邻居文本与 IP 台账关联，并释放旧 SSH 会话、
    失效拓扑缓存。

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

    category = _safe_text(body.get('device_category'))
    username = _safe_text(body.get('username'))
    password = body.get('password') or ''
    port_str = str(body.get('port') or '22').strip()
    new_ip = _safe_text(body.get('ip'))

    if not all([category, username, port_str]):
        return JsonResponse({'ok': False, 'error': '必填字段不能为空'}, status=400)

    if new_ip and new_ip != device.ip_address:
        try:
            ipaddress.ip_address(new_ip)
        except ValueError:
            return JsonResponse({'ok': False, 'error': '管理 IP 格式无效'}, status=400)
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

    old_ip = device.ip_address
    ip_changed = bool(new_ip and new_ip != old_ip)
    if ip_changed:
        device.ip_address = new_ip
        update_fields.append('ip_address')

    if password:
        device.password = password
        update_fields.append('password_enc')

    try:
        with transaction.atomic():
            device.save(update_fields=update_fields)
            if ip_changed:
                DevicePort.objects.filter(peer_device_text=old_ip).update(
                    peer_device_text=new_ip,
                )
                IPRecord.objects.filter(ip=old_ip, device_id__isnull=True).update(
                    device=device,
                )
    except IntegrityError:
        return JsonResponse({'ok': False, 'error': f'IP {new_ip} 已被其他设备占用'}, status=400)

    if password:
        from .common import _credential_error_clear
        _credential_error_clear(device.id)
    if ip_changed:
        _close_device_sessions(device.id)
        invalidate_topology_cache()
    from ..audit import log_operation
    log_operation('device', 'device_update', device=device,
                  detail=f'类型 {category}' + (f'，IP {old_ip} → {new_ip}' if ip_changed else '')
                  + ('，更新密码' if password else ''))

    return JsonResponse({'ok': True, 'device': device_to_dict(device)})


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

    devices = list(Device.objects.filter(id__in=ids))
    device_ids = [d.id for d in devices]
    backup_records = list(BackupRecord.objects.filter(device_id__in=device_ids))
    # 先删除数据库记录，成功后再清理磁盘文件，避免记录删除失败时备份文件已丢失
    with transaction.atomic():
        deleted, _ = Device.objects.filter(id__in=device_ids).delete()
    for b in backup_records:
        _delete_backup_file(b)
    for did in device_ids:
        _close_device_sessions(did)
    invalidate_topology_cache()
    from ..audit import log_operation
    log_operation('device', 'device_delete',
                  device_name=', '.join(d.name for d in devices[:5]),
                  detail=f'删除 {deleted} 台设备')
    return JsonResponse({'ok': True, 'deleted': deleted})


@require_http_methods(['POST'])
@offload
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
        from ..audit import log_operation
        log_operation('collect', 'device_collect', result='failure', device=device,
                      detail=msg, level='WARNING')
        return JsonResponse({'ok': False, 'error': msg, 'code': code}, status=400)

    if info.get('hostname'):
        device.name = info['hostname']
    device.vendor = info.get('vendor') or device.vendor
    device.model = info.get('model') or device.model
    device.serial_number = info.get('serial') or device.serial_number
    device.os_type = info.get('os_type') or device.os_type
    device.os_version = info.get('os_version') or device.os_version
    device.netmiko_type = info.get('netmiko_type') or device.netmiko_type

    # 每次采集自动识别来源：命中 EVE-NG intel 目录即为模拟器并按目录校准类型
    from .common import detect_device_source
    guessed_category, is_sim, _ = detect_device_source({
        'hostname': device.name, 'vendor': device.vendor,
        'model': device.model, 'os_type': device.os_type,
        'netmiko_type': device.netmiko_type,
    })
    device.is_simulator = is_sim
    if is_sim and guessed_category:
        device.device_category = guessed_category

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
    from ..audit import log_operation
    log_operation('collect', 'device_collect', device=device,
                  detail=f'采集成功 {info.get("vendor") or "未知"} {info.get("model") or ""}'.strip())
    return JsonResponse({'ok': True, 'device': device_to_dict(device)})


@require_http_methods(['POST'])
@offload
def api_device_scan(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    targets = _safe_text(body.get('targets'))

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


@require_http_methods(['GET'])
async def api_device_status_stream(request):
    import asyncio
    from asgiref.sync import sync_to_async
    from channels.db import database_sync_to_async
    from .common import _compute_device_status, _managed_devices

    def _snapshot():
        qs = _managed_devices().order_by('id')
        return [{'id': d.id, 'status': _compute_device_status(d)[0]} for d in qs]

    async def event_stream():
        try:
            while not await request.is_disconnected():
                try:
                    devices = await database_sync_to_async(_snapshot)()
                    yield f"data: {json.dumps({'ok': True, 'devices': devices})}\n\n"
                except Exception as e:
                    yield f"data: {json.dumps({'ok': False, 'error': str(e)})}\n\n"
                await asyncio.sleep(5)
        finally:
            # 与 database_sync_to_async(_snapshot) 共用 thread-sensitive 线程，避免跨线程关闭报错
            await sync_to_async(connection.close, thread_sensitive=True)()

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

    reasons = []
    if status == 'offline':
        reasons.append('超过 150 秒未收到监控心跳')
    else:
        if d.cpu_usage is not None and d.cpu_usage >= 80:
            reasons.append(f'CPU 使用率偏高（{d.cpu_usage}%）')
        if d.mem_usage is not None and d.mem_usage >= 90:
            reasons.append(f'内存使用率偏高（{d.mem_usage}%）')
        if d.temperature is not None and d.temperature >= 70:
            reasons.append(f'温度过高（{d.temperature}°C）')
        if d.fan_status == 'err':
            reasons.append('风扇异常')
        if d.power_status == 'err':
            reasons.append('电源异常')

    device_info = {
        'id': d.id,
        'name': d.name,
        'ip': d.ip_address or '',
        'port': d.port or 22,
        'type': d.device_category,
        'vendor': d.vendor or '',
        'model': d.model or '',
        'serial': d.serial_number or '',
        'os': d.os_type or '',
        'version': d.os_version or '',
        'uptime': d.uptime or '',
        'status': status,
        'statusReason': '；'.join(reasons) if reasons else '运行正常',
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

    all_ports = list(DevicePort.objects.filter(device=d).select_related('peer_device').order_by('name'))
    port_stats = {'total': len(all_ports), 'up': 0, 'down': 0, 'other': 0}
    for p in all_ports:
        if p.status == 'up':
            port_stats['up'] += 1
        elif p.status == 'down':
            port_stats['down'] += 1
        else:
            port_stats['other'] += 1

    _lag_re = re.compile(r'属于\s+(.+?)\s*[（(](\d+)\s*口聚合')
    # 优先展示 Up、有邻接或聚合成员的端口，避免按名称字母序截断掉活跃口
    def _port_sort_key(p):
        extra = p.extra or {}
        has_peer = bool(p.peer_device_id or p.peer_port or (p.peer_device_text or '').strip())
        is_agg = p.port_type == '聚合成员' or bool(extra.get('isAggregated'))
        return (0 if p.status == 'up' else 1, 0 if (has_peer or is_agg) else 1, p.name)

    ordered_ports = sorted(all_ports, key=_port_sort_key)
    ports = []
    lag_groups = set()
    lag_member_count = 0
    for p in ordered_ports[:60]:
        extra = p.extra or {}
        lag_match = _lag_re.search(p.description or '')
        is_agg = p.port_type == '聚合成员' or bool(extra.get('isAggregated'))
        lag_group = ''
        if is_agg:
            lag_member_count += 1
            lag_group = lag_match.group(1) if lag_match else ''
            if lag_group:
                lag_groups.add(lag_group)
        ports.append({
            'id': p.id,
            'name': p.name,
            'portType': p.port_type,
            'speed': p.speed,
            'description': p.description,
            'status': p.status,
            'statusLabel': p.get_status_display(),
            'inUtil': extra.get('inUtil'),
            'outUtil': extra.get('outUtil'),
            'isAggregated': is_agg,
            'lagGroup': lag_group,
            'peerDeviceName': p.peer_device.name if p.peer_device else p.peer_device_text,
            'peerPort': p.peer_port,
        })

    peer_status = {
        pid: _compute_device_status(pd)[0]
        for pid, pd in ((x.peer_device_id, x.peer_device) for x in all_ports if x.peer_device)
    }
    neighbors = []
    seen = set()
    for p in all_ports:
        if not p.peer_device:
            continue
        key = (p.peer_device_id, p.peer_port)
        if key in seen:
            continue
        seen.add(key)
        extra = p.extra or {}
        if len(neighbors) < 20:
            neighbors.append({
                'peerDeviceId': p.peer_device_id,
                'peerDeviceName': p.peer_device.name,
                'peerDeviceIp': p.peer_device.ip_address or '',
                'peerStatus': peer_status.get(p.peer_device_id, 'unknown'),
                'localPort': p.name,
                'remotePort': p.peer_port,
                'inUtil': extra.get('inUtil'),
                'outUtil': extra.get('outUtil'),
            })

    # 端口/LLDP 采样时间取端口表最新更新时间
    collected_at = ''
    if all_ports:
        latest_update = max(p.updated_at for p in all_ports)
        collected_at = _fmt_dt(latest_update)

    backups = list(BackupRecord.objects.filter(device=d, backup_type='config')
                   .order_by('-created_at').values_list('created_at', flat=True)[:1])
    backup_summary = {
        'lastBackupAt': _fmt_dt(backups[0]) if backups else '',
        'backupCount': BackupRecord.objects.filter(device=d, backup_type='config').count(),
    }

    summary = {
        'portTotal': port_stats['total'],
        'portUp': port_stats['up'],
        'portDown': port_stats['down'],
        'linkCount': len(seen),
        'lagCount': len(lag_groups),
        'lagMemberCount': lag_member_count,
    }

    return JsonResponse({
        'ok': True,
        'device': device_info,
        'metrics': metrics,
        'ports': ports,
        'portTotal': port_stats['total'],
        'portStats': port_stats,
        'neighbors': neighbors,
        'summary': summary,
        'collectedAt': collected_at,
        'backup': backup_summary,
    })
