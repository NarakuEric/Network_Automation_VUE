import json
import re
import threading
import logging
logger = logging.getLogger(__name__)
from django.db import IntegrityError
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from ..models import (
    Device, DevicePort,
)
from ..utils import (
    collect_lldp_neighbors,
    collect_aggregations,
    collect_interface_rates,
    resolve_lldp_remote_port,
)
from .common import _PORT_EXTRA_KEYS, _COLLECT_LOCKS, _COLLECT_LOCKS_GUARD
from .common import offload, _safe_text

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

    kw = (request.GET.get('q') or '').strip()
    if kw:
        from django.db.models import Q
        qs = qs.filter(
            Q(name__icontains=kw) | Q(port_type__icontains=kw) |
            Q(description__icontains=kw) | Q(peer_device_text__icontains=kw) |
            Q(peer_port__icontains=kw) | Q(device__name__icontains=kw),
        )

    qs = qs.select_related('device').order_by('device__name', 'id')
    total = qs.count()
    try:
        page = max(1, int(request.GET.get('page') or 1))
        size = min(200, max(1, int(request.GET.get('size') or 100)))
    except (TypeError, ValueError):
        page, size = 1, 100
    start = (page - 1) * size

    return JsonResponse({
        'ok': True,
        'total': total,
        'page': page,
        'size': size,
        'ports': [p.to_dict() for p in qs[start:start + size]],
    })


@require_http_methods(['POST'])
def api_port_add(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    device_id = body.get('device_id')
    name = _safe_text(body.get('name'))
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
        peer_name_text = _safe_text(body['peer_device_name'])
        peer_device = Device.objects.filter(name__iexact=peer_name_text).first()

    valid_status = {c[0] for c in DevicePort.STATUS_CHOICES}
    status = (body.get('status') or 'unknown').strip()
    if status not in valid_status:
        return JsonResponse({'ok': False, 'error': '端口状态无效'}, status=400)

    try:
        port = DevicePort.objects.create(
            device=device,
            name=name,
            port_type=_safe_text(body.get('port_type')),
            speed=_safe_text(body.get('speed')),
            status=status,
            description=_safe_text(body.get('description')),
            peer_device=peer_device,
            peer_device_text=peer_name_text,
            peer_port=_safe_text(body.get('peer_port')),
            is_auto=False,
            extra=_clean_extra(body.get('extra')),
        )
    except IntegrityError:
        return JsonResponse(
            {'ok': False, 'error': f'端口 {name} 已存在'}, status=400)

    return JsonResponse({'ok': True, 'port': port.to_dict()})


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
        port.name = _safe_text(body['name'])
    if 'port_type' in body:   port.port_type = _safe_text(body['port_type'])
    if 'speed' in body:       port.speed = _safe_text(body['speed'])
    if 'status' in body:
        status = str(body['status'] or 'unknown').strip()
        if status not in {c[0] for c in DevicePort.STATUS_CHOICES}:
            return JsonResponse({'ok': False, 'error': '端口状态无效'}, status=400)
        port.status = status
    if 'description' in body: port.description = _safe_text(body['description'])
    if 'peer_port' in body:   port.peer_port = _safe_text(body['peer_port'])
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
        name = _safe_text(body['peer_device_name'])
        port.peer_device_text = name
        if name:
            port.peer_device = Device.objects.filter(name__iexact=name).first()
        else:
            port.peer_device = None

    port.save()
    return JsonResponse({'ok': True, 'port': port.to_dict()})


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


def _match_peer_device(peer_name):
    """
    按 LLDP 系统名匹配已纳管设备，返回 (设备对象, 规范显示名)。
    Cisco/Juniper 常广播 FQDN（如 Cisco_Vios_R1.cisco.com），
    命中台账后统一显示台账设备名，避免同一个对端出现多种写法。
    """
    name = (peer_name or '').strip()
    if not name:
        return None, ''
    peer = Device.objects.filter(ip_address=name).first()
    if not peer:
        peer = Device.objects.filter(name__iexact=name).first()
    short = name.rstrip('.').split('.')[0].strip()
    if not peer and short:
        peer = Device.objects.filter(name__iexact=short).first()
    if not peer and short:
        peer = Device.objects.filter(name__icontains=short).first()
    return peer, (peer.name if peer else name)


def _get_collect_lock(device_id):
    with _COLLECT_LOCKS_GUARD:
        # 字典超过阈值时清理未被持有的空闲锁，避免长期运行缓慢累积
        if len(_COLLECT_LOCKS) > 256:
            for key in [k for k, lock in _COLLECT_LOCKS.items() if not lock.locked()]:
                _COLLECT_LOCKS.pop(key, None)
        if device_id not in _COLLECT_LOCKS:
            _COLLECT_LOCKS[device_id] = threading.Lock()
        return _COLLECT_LOCKS[device_id]


@require_http_methods(['POST'])
@offload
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

    with _get_collect_lock(device_id):
        return _collect_ports_for_device(device)


def _auto_status(intf_rates, port_name):
    """按采集到的真实接口状态映射，取代写死的 up。"""
    rate = intf_rates.get(port_name) or {}
    raw = str(rate.get('status') or '').lower()
    if raw in ('up', 'down', 'admin_down'):
        return raw
    return 'unknown'


def _auto_extra(intf_rates, port_name):
    rate = intf_rates.get(port_name) or {}
    return {
        'inUtil': rate.get('in_uti', 0),
        'outUtil': rate.get('out_uti', 0),
    }


def _collect_ports_for_device(device):
    intf_rates = {}
    try:
        intf_rates = collect_interface_rates(device) or {}
    except Exception as e:
        logger.warning('[port-collect] %s 速率采集失败: %s', device.name, e)

    neighbors = []
    try:
        neighbors = collect_lldp_neighbors(device) or []
    except Exception as e:
        logger.info(f'[port-collect] {device.name} LLDP 采集失败: {e}')

    aggs = {}
    try:
        aggs = collect_aggregations(device) or {}
    except Exception as e:
        logger.info(f'[port-collect] {device.name} 聚合采集失败: {e}')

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

        peer_dev, peer_display = _match_peer_device(nb.get('neighbor_name'))
        # Juniper 默认以 SNMP ifIndex 作为 LLDP 端口 ID，映射回真实接口名
        peer_port = resolve_lldp_remote_port(peer_dev, nb.get('neighbor_port'))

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
                    'peer_device_text': peer_display,
                    'peer_port': peer_port,
                    'status': _auto_status(intf_rates, local_port),
                    'port_type': port_type,
                    'description': desc,
                    'is_auto': True,
                    'speed': speed_val,
                    'extra': _auto_extra(intf_rates, local_port),
                },
            )
        except IntegrityError:
            obj = DevicePort.objects.get(device=device, name=local_port)
            is_new = False
        if is_new:
            created += 1
        else:
            rate_info = intf_rates.get(local_port, {})
            if rate_info:
                obj.status = _auto_status(intf_rates, local_port)
                obj.extra = {**(obj.extra or {}), **_auto_extra(intf_rates, local_port)}
            if rate_info.get('speed'):
                obj.speed = _clean_speed(rate_info['speed'])
            obj.peer_device = peer_dev
            obj.peer_device_text = peer_display
            obj.peer_port = peer_port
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
                    'status': _auto_status(intf_rates, gname),
                    'description': desc,
                    'is_auto': True,
                    'speed': agg_speed,
                    'extra': _auto_extra(intf_rates, gname),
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
            if intf_rates.get(gname):
                obj.status = _auto_status(intf_rates, gname)
                obj.extra = {**(obj.extra or {}), **_auto_extra(intf_rates, gname)}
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
                        'status': _auto_status(intf_rates, mname),
                        'is_auto': True,
                        'speed': member_speed,
                        'extra': _auto_extra(intf_rates, mname),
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
                if intf_rates.get(mname):
                    mobj.status = _auto_status(intf_rates, mname)
                    mobj.extra = {**(mobj.extra or {}), **_auto_extra(intf_rates, mname)}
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
