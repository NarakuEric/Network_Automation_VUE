import json
import re
import logging
logger = logging.getLogger(__name__)
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from ..models import (
    Device, CommandTemplate, CollectEvent, _fmt_dt,
)
from .common import offload, _safe_text
from ..utils import (
    classify_connect_error,
    DISABLED_ALGORITHMS_FOR_LEGACY,
    _safe_ssh_connect,
    is_readonly_command,
)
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
            'updated': _fmt_dt(c.updated_at),
        } for c in qs],
    })


@require_http_methods(['POST'])
def api_command_add(request):
    """POST /api/commands/add/ —— 新建命令模板。"""
    from .common import _to_bool
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    name = _safe_text(body.get('name'))
    command = _safe_text(body.get('command'))
    vendor = _safe_text(body.get('vendor'))

    if not name or not command:
        return JsonResponse({'ok': False, 'error': '名称和命令必填'}, status=400)

    if vendor not in ['', 'cisco', 'huawei', 'h3c', 'juniper', 'linux']:
        return JsonResponse({'ok': False, 'error': '厂商无效'}, status=400)

    c = CommandTemplate.objects.create(
        name=name,
        vendor=vendor,
        command=command,
        category=_safe_text(body.get('category')),
        description=_safe_text(body.get('description')),
        enabled=_to_bool(body.get('enabled'), True),
    )
    return JsonResponse({'ok': True, 'id': c.id})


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
        v = _safe_text(body['name'])
        if v:
            c.name = v
    if 'vendor' in body:
        v = _safe_text(body['vendor'])
        if v not in ['', 'cisco', 'huawei', 'h3c', 'juniper', 'linux']:
            return JsonResponse({'ok': False, 'error': '厂商无效'}, status=400)
        c.vendor = v
    if 'command' in body:
        v = _safe_text(body['command'])
        if v:
            c.command = v
    if 'category' in body:
        c.category = _safe_text(body['category'])
    if 'description' in body:
        c.description = _safe_text(body['description'])
    if 'enabled' in body:
        c.enabled = _to_bool(body['enabled'], c.enabled)
    c.save()

    return JsonResponse({'ok': True})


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
            'updated': _fmt_dt(e.updated_at),
        })
    return JsonResponse({'ok': True, 'events': events})


@require_http_methods(['POST'])
def api_event_add(request):
    from .common import _to_bool
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    name = _safe_text(body.get('name'))
    command_ids = body.get('command_ids') or []

    if not name:
        return JsonResponse({'ok': False, 'error': '事件名称必填'}, status=400)
    if not isinstance(command_ids, list) or not command_ids:
        return JsonResponse({'ok': False, 'error': '至少选一条命令'}, status=400)

    e = CollectEvent.objects.create(
        name=name,
        description=_safe_text(body.get('description')),
        enabled=_to_bool(body.get('enabled'), True),
    )
    e.commands.set(CommandTemplate.objects.filter(id__in=command_ids))

    return JsonResponse({'ok': True, 'id': e.id})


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
        v = _safe_text(body['name'])
        if v:
            e.name = v
    if 'description' in body:
        e.description = _safe_text(body['description'])
    if 'enabled' in body:
        e.enabled = _to_bool(body['enabled'], e.enabled)
    e.save()

    command_ids = body.get('command_ids')
    if isinstance(command_ids, list) and command_ids:
        e.commands.set(CommandTemplate.objects.filter(id__in=command_ids))

    return JsonResponse({'ok': True})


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


@require_http_methods(['POST'])
@offload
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

    # 信息采集只允许只读命令，禁止以采集名义执行 reload/undo 等配置变更
    unsafe = [c.command for c in commands if not is_readonly_command(c.command)]
    if unsafe:
        return JsonResponse({
            'ok': False,
            'error': f'采集事件仅允许只读查询命令，已拒绝：{unsafe[0]}',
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
        conn = _safe_ssh_connect(**base)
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
        now_local = timezone.localtime(timezone.now())
        ts = now_local.strftime('%Y%m%d-%H%M%S')
        filename = re.sub(r'[^\w\.\-]', '_',
                          f'{device.name}-{event.name}-{ts}.txt')

        parts = []
        parts.append(f'# 设备 : {device.name} ({device.ip_address})')
        parts.append(f'# 事件 : {event.name}')
        parts.append(f'# 时间 : {now_local.strftime("%Y-%m-%d %H:%M:%S")}')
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
        logger.info(f'[collect-save] 持久化失败: {e}')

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
