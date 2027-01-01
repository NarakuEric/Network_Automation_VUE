import json
import logging
logger = logging.getLogger(__name__)
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from ..models import (
    Device,
)
from .common import offload, _safe_text
from ..utils import (
    open_config_session,
    exec_config_command,
    close_config_session,
    save_config_on_session,
    classify_connect_error,
    is_dangerous_command,
)
@require_http_methods(['POST'])
@offload
def api_config_connect(request):
    """
    POST /api/config/connect/

    请求体：
        { device_id }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    device_id = body.get('device_id')
    if not device_id:
        return JsonResponse({'ok': False, 'error': '未指定设备'}, status=400)

    try:
        device = Device.objects.get(id=device_id)
    except Device.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '设备不存在'}, status=404)

    try:
        session_id, elapsed, device_type, cli = open_config_session(device)
    except Exception as e:
        code, msg = classify_connect_error(e)
        from ..audit import log_operation
        log_operation('config', 'config_connect', result='failure', device=device,
                      detail=msg, level='WARNING')
        return JsonResponse({'ok': False, 'error': msg, 'code': code}, status=400)
    from ..audit import log_operation
    log_operation('config', 'config_connect', device=device,
                  detail=f'建立配置会话 {device_type}', duration_ms=int(elapsed * 1000))

    return JsonResponse({
        'ok': True,
        'session_id': session_id,
        'elapsed': elapsed,
        'device_type': device_type,
        'vendor': device.vendor,
        'cli': cli,
    })


@require_http_methods(['POST'])
@offload
def api_config_exec(request):
    """
    POST /api/config/exec/

    请求体：
        { session_id, command }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    session_id = body.get('session_id')
    command = _safe_text(body.get('command'))
    confirm = bool(body.get('confirm'))

    if not session_id or not command:
        return JsonResponse({'ok': False, 'error': '缺少参数'}, status=400)

    from ..audit import log_operation, command_summary
    from ..utils import _CONFIG_SESSIONS
    sess = _CONFIG_SESSIONS.get(session_id) or {}
    dev = Device.objects.filter(id=sess.get('device_id')).first()
    summary = command_summary(command)

    if is_dangerous_command(command) and not confirm:
        log_operation('config', 'config_exec', result='denied', device=dev,
                      detail=f'危险命令需二次确认：{summary}', level='WARNING')
        return JsonResponse({
            'ok': False,
            'code': 'danger_confirm_required',
            'error': '该命令可能影响设备运行或配置，请二次确认后执行',
        }, status=400)

    try:
        output = exec_config_command(session_id, command, confirm_danger=confirm) or ''
    except Exception as e:
        log_operation('config', 'config_exec', result='failure', device=dev,
                      detail=f'{summary}：{str(e)[:120]}', level='WARNING')
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)

    err = None
    low = output.lower()
    for kw in ('unrecognized', 'invalid input', 'syntax error',
               'incomplete command', 'ambiguous command', 'error:'):
        if kw in low:
            err = '设备拒绝了该命令'
            break

    log_operation('config', 'config_exec', result='failure' if err else 'success',
                  device=dev, detail=summary + (f'：{err}' if err else ''),
                  level='WARNING' if err else 'INFO')
    return JsonResponse({'ok': True, 'output': output, 'error': err})


@require_http_methods(['POST'])
@offload
def api_config_save(request):
    """
    POST /api/config/save/

    请求体：
        { session_id }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    session_id = body.get('session_id')
    if not session_id:
        return JsonResponse({'ok': False, 'error': '缺少 session_id'}, status=400)

    from ..audit import log_operation
    from ..utils import _CONFIG_SESSIONS
    dev = Device.objects.filter(id=(_CONFIG_SESSIONS.get(session_id) or {}).get('device_id')).first()
    try:
        output = save_config_on_session(session_id)
    except Exception as e:
        log_operation('config', 'config_save', result='failure', device=dev,
                      detail=str(e)[:120], level='WARNING')
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)
    log_operation('config', 'config_save', device=dev, detail='保存设备配置')
    return JsonResponse({'ok': True, 'output': output})


@require_http_methods(['POST'])
def api_config_disconnect(request):
    """
    POST /api/config/disconnect/

    请求体：
        { session_id }
    """
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    session_id = body.get('session_id')
    if session_id:
        close_config_session(session_id)

    return JsonResponse({'ok': True})
