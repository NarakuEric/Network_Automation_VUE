"""日志中心 API：操作审计查询 / 运行日志查看 / 导出 / 清空 / 前端异常上报。"""
import csv
import json
import io
import re
import time
import logging
from pathlib import Path

from django.conf import settings
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_http_methods

from ..audit import log_operation, prune_operation_logs, sanitize_text
from ..models import OperationLog

logger = logging.getLogger(__name__)

_LINE_RE = re.compile(
    r'^(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) '
    r'\[(?P<level>[A-Z]+)\] (?P<logger>[^:]+): (?P<message>.*)$'
)
_LAST_PRUNE = 0.0


def _page_params(request):
    try:
        page = max(1, int(request.GET.get('page') or 1))
        size = min(200, max(1, int(request.GET.get('size') or 50)))
    except (TypeError, ValueError):
        page, size = 1, 50
    return page, size


def _log_files():
    base = Path(settings.NAOP_DATA_DIR) / 'naop.log'
    return [base] + [Path(str(base) + f'.{i}') for i in range(1, 6)]


def _parse_run_log(request, level, q):
    """读取 naop.log 及轮转文件，返回倒序（最新在前）的日志行。"""
    files = [f for f in _log_files() if f.exists()]
    rows = []
    for f in files:
        try:
            text = f.read_text(encoding='utf-8', errors='replace')
            for line in text.splitlines():
                m = _LINE_RE.match(line)
                if m:
                    item = {
                        'time': m.group('time').replace(',', '.'),
                        'level': m.group('level'),
                        'logger': m.group('logger'),
                        'message': m.group('message'),
                        'file': f.name,
                    }
                else:
                    item = {'time': '', 'level': 'INFO', 'logger': '', 'message': line, 'file': f.name}
                if level and item['level'] != level:
                    continue
                if q and q.lower() not in item['message'].lower() and q.lower() not in item['logger'].lower():
                    continue
                rows.append(item)
        except OSError as e:
            logger.warning('[logs] 读取 %s 失败: %s', f.name, e)
    rows.reverse()
    return rows, [f.name for f in files]


def _query_audit(request):
    global _LAST_PRUNE
    now = time.time()
    if now - _LAST_PRUNE > 600:
        prune_operation_logs()
        _LAST_PRUNE = now

    qs = OperationLog.objects.all()
    level = (request.GET.get('level') or '').strip().upper()
    category = (request.GET.get('category') or '').strip()
    result = (request.GET.get('result') or '').strip()
    q = (request.GET.get('q') or '').strip()
    device = (request.GET.get('device') or '').strip()
    start = (request.GET.get('start') or '').strip()
    end = (request.GET.get('end') or '').strip()

    if level:
        qs = qs.filter(level=level)
    if category:
        qs = qs.filter(category=category)
    if result:
        qs = qs.filter(result=result)
    if device:
        qs = qs.filter(Q(device_name__icontains=device) | Q(device_ip__icontains=device))
    if q:
        qs = qs.filter(Q(action__icontains=q) | Q(detail__icontains=q)
                       | Q(device_name__icontains=q) | Q(device_ip__icontains=q))
    if start:
        try:
            from django.utils.dateparse import parse_datetime
            from django.utils import timezone
            dt = parse_datetime(start)
            if dt:
                if timezone.is_naive(dt):
                    dt = timezone.make_aware(dt)
                qs = qs.filter(created_at__gte=dt)
        except Exception:
            pass
    if end:
        try:
            from django.utils.dateparse import parse_datetime
            from django.utils import timezone
            dt = parse_datetime(end)
            if dt:
                if timezone.is_naive(dt):
                    dt = timezone.make_aware(dt)
                qs = qs.filter(created_at__lte=dt)
        except Exception:
            pass
    return qs, level, q


@require_http_methods(['GET'])
def api_logs_list(request):
    source = (request.GET.get('source') or 'audit').strip().lower()
    page, size = _page_params(request)
    if source == 'file':
        level = (request.GET.get('level') or '').strip().upper()
        q = (request.GET.get('q') or '').strip()
        rows, files = _parse_run_log(request, level, q)
        total = len(rows)
        start = (page - 1) * size
        return JsonResponse({
            'ok': True, 'source': 'file', 'total': total, 'page': page, 'size': size,
            'files': files, 'logs': rows[start:start + size],
        })

    qs, _, _ = _query_audit(request)
    total = qs.count()
    start = (page - 1) * size
    return JsonResponse({
        'ok': True, 'source': 'audit', 'total': total, 'page': page, 'size': size,
        'logs': [x.to_dict() for x in qs[start:start + size]],
    })


@require_http_methods(['POST'])
def api_logs_clear(request):
    try:
        body = json.loads(request.body or '{}')
    except (ValueError, TypeError):
        body = {}
    source = (body.get('source') or 'audit').strip().lower()
    if source == 'file':
        count = 0
        for f in _log_files():
            if f.exists():
                try:
                    f.write_text('', encoding='utf-8')
                    count += 1
                except OSError as e:
                    logger.warning('[logs] 清空 %s 失败: %s', f.name, e)
        log_operation('system', 'logs_clear', detail=f'清空运行日志（{count} 个文件）')
        return JsonResponse({'ok': True, 'cleared': count})
    deleted, _ = OperationLog.objects.all().delete()
    log_operation('system', 'logs_clear', detail=f'清空操作审计（{deleted} 条）')
    return JsonResponse({'ok': True, 'deleted': deleted})


@require_http_methods(['GET'])
def api_logs_export(request):
    source = (request.GET.get('source') or 'audit').strip().lower()
    buf = io.StringIO()
    writer = csv.writer(buf)
    if source == 'file':
        level = (request.GET.get('level') or '').strip().upper()
        q = (request.GET.get('q') or '').strip()
        rows, _ = _parse_run_log(request, level, q)
        writer.writerow(['时间', '级别', '模块', '文件', '内容'])
        for r in rows[:5000]:
            writer.writerow([r['time'], r['level'], r['logger'], r['file'], sanitize_text(r['message'])])
        filename = 'naop-run-logs.csv'
    else:
        qs, _, _ = _query_audit(request)
        writer.writerow(['时间', '级别', '类别', '操作', '设备', 'IP', '结果', '耗时(ms)', '摘要'])
        for r in [x.to_dict() for x in qs[:5000]]:
            writer.writerow([r['time'], r['level'], r['categoryLabel'], r['action'],
                             r['deviceName'], r['deviceIp'], r['result'],
                             r['durationMs'] if r['durationMs'] is not None else '',
                             sanitize_text(r['detail'])])
        filename = 'naop-audit-logs.csv'
    resp = HttpResponse('\ufeff' + buf.getvalue(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{filename}"'
    return resp


@require_http_methods(['POST'])
def api_logs_frontend(request):
    try:
        body = json.loads(request.body or '{}')
    except (ValueError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)
    level = (body.get('level') or 'ERROR').strip().upper()
    if level not in ('INFO', 'WARNING', 'ERROR'):
        level = 'ERROR'
    message = sanitize_text(body.get('message'), 400)
    if not message:
        return JsonResponse({'ok': False, 'error': '缺少错误信息'}, status=400)
    url = sanitize_text(body.get('url'), 120)
    log_operation('frontend', 'frontend_error', result='failure', level=level,
                  device_name='前端', detail=f'{message}' + (f' @ {url}' if url else ''))
    return JsonResponse({'ok': True})
