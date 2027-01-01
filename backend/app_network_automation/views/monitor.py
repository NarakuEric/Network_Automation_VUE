from datetime import timedelta
import logging
logger = logging.getLogger(__name__)
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.db.models import F, ExpressionWrapper, FloatField
from ..models import (
    Device, _fmt_dt,
)
from ..utils import (
    collect_device_info,
    classify_connect_error,
)
from .common import _METRIC_SKIP_SECONDS

def _refresh_device_metrics(device):
    from .common import (
        _metric_fail_check, _metric_fail_on_auth, _metric_fail_on_success,
        _credential_error_mark, _credential_error_clear,
    )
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
        if code in ('auth', 'credential'):
            if code == 'credential':
                _credential_error_mark(device.id)
            tripped, count = _metric_fail_on_auth(device)
            if tripped:
                logger.error(
                    '[metrics] %s (%s) 连续 %d 次凭据异常（%s），'
                    '熔断 %d 分钟。请立即检查数据库中的密码 / 密钥！',
                    device.name, device.ip_address, count, code,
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
    _credential_error_clear(device.id)

    device.cpu_usage = metrics.get('cpu')
    device.mem_usage = metrics.get('mem')
    device.temperature = metrics.get('temp')
    device.fan_status = metrics.get('fan', '') or ''
    device.power_status = metrics.get('power', '') or ''
    device.uptime = metrics.get('uptime', '') or ''
    device.monitor_updated = timezone.now()
    device.save(update_fields=[
        'cpu_usage', 'mem_usage', 'temperature',
        'fan_status', 'power_status', 'uptime', 'monitor_updated',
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
            'updated_at': _fmt_dt(d.monitor_updated),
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

    # 与 _compute_device_status 保持同一阈值（>=）并纳入离线设备
    from .common import _compute_device_status
    alarm_data = []
    for d in Device.objects.filter(is_managed=True).order_by('id'):
        status, _ = _compute_device_status(d)
        reasons = []
        if status == 'offline':
            reasons.append('设备离线（超过 150 秒未收到心跳）')
        else:
            if d.cpu_usage is not None and d.cpu_usage >= 80:
                reasons.append(f'CPU {d.cpu_usage}%')
            if d.mem_usage is not None and d.mem_usage >= 90:
                reasons.append(f'MEM {d.mem_usage}%')
            if d.temperature is not None and d.temperature >= 70:
                reasons.append(f'温度 {d.temperature}°C')
            if d.fan_status == 'err': reasons.append('风扇异常')
            if d.power_status == 'err': reasons.append('电源异常')
        if reasons:
            alarm_data.append({
                'id': d.id,
                'name': d.name,
                'ip': d.ip_address,
                'status': status,
                'reasons': reasons,
            })
    alarm_data.sort(key=lambda x: (x['status'] != 'offline', x['id']))
    alarm_data = alarm_data[:20]

    return JsonResponse({
        'ok': True,
        'top5': top5_data,
        'alarms': alarm_data,
    })
