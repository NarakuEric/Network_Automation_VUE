import json
import logging
logger = logging.getLogger(__name__)
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from ..models import (
    DevicePort, Subnet, IPRecord,
    BackupRecord,
)
@require_http_methods(['GET'])
def api_dashboard_stats(request):
    from .common import _compute_device_status, _managed_devices
    devices = list(_managed_devices())
    total = len(devices)

    categories = ('router', 'switch', 'firewall', 'ac', 'server')
    by_type = {c: 0 for c in categories}
    by_status = {'online': 0, 'offline': 0, 'alarm': 0}
    by_vendor = {}

    for d in devices:
        t = d.device_category or 'switch'
        by_type[t] = by_type.get(t, 0) + 1

        status, _ = _compute_device_status(d)
        by_status[status] += 1

        v = d.vendor or '未知'
        if v not in by_vendor:
            by_vendor[v] = {c: 0 for c in categories}
            by_vendor[v]['total'] = 0

        if t in categories:
            by_vendor[v][t] += 1
            by_vendor[v]['total'] += 1

    by_vendor = {k: v for k, v in by_vendor.items() if v['total'] > 0}

    return JsonResponse({
        'ok': True,
        'total': total,
        'by_type': by_type,
        'by_status': by_status,
        'by_vendor': by_vendor,
    })


@require_http_methods(['GET'])
def api_report_inspection(request):
    """GET /api/report/inspection/ —— 生成当前设备与告警的巡检报告（Markdown）。"""
    from .common import _compute_device_status, _managed_devices
    from .monitor import api_dashboard_monitor_summary

    devices = list(_managed_devices())
    categories = ('router', 'switch', 'firewall', 'ac', 'server')
    type_names = {'router': '路由器', 'switch': '交换机', 'firewall': '防火墙', 'ac': '无线控制器', 'server': '服务器'}
    by_type = {c: 0 for c in categories}
    by_status = {'online': 0, 'offline': 0, 'alarm': 0}
    by_vendor = {}
    for d in devices:
        t = d.device_category or 'switch'
        by_type[t] = by_type.get(t, 0) + 1
        status, _ = _compute_device_status(d)
        by_status[status] += 1
        v = d.vendor or '未知'
        by_vendor[v] = by_vendor.get(v, 0) + 1

    alarms = json.loads(api_dashboard_monitor_summary(request).content).get('alarms', [])
    now = timezone.localtime()
    lines = [
        '# 网络自动化巡检报告',
        '',
        f'- 生成时间：{now.strftime("%Y-%m-%d %H:%M:%S")}',
        f'- 纳管设备总数：{len(devices)}',
        f'- 在线 {by_status["online"]} / 告警 {by_status["alarm"]} / 离线 {by_status["offline"]}',
        '',
        '## 设备类型分布',
        '',
        '| 类型 | 数量 |',
        '| --- | ---: |',
    ]
    lines += [f'| {type_names[c]} | {by_type[c]} |' for c in categories]
    lines += ['', '## 厂商分布', '', '| 厂商 | 数量 |', '| --- | ---: |']
    lines += [f'| {v} | {n} |' for v, n in sorted(by_vendor.items(), key=lambda x: -x[1])]
    lines += [
        '',
        '## 当前告警',
        '',
    ]
    if alarms:
        for a in alarms:
            lines.append(f'- {a["name"]}（{a.get("ip") or "无IP"}）：{"、".join(a.get("reasons") or [])}')
    else:
        lines.append('暂无告警。')
    lines += [
        '',
        '## 资源台账统计',
        '',
        f'- 备份记录：{BackupRecord.objects.count()} 条',
        f'- 端口记录：{DevicePort.objects.count()} 条',
        f'- 网段记录：{Subnet.objects.count()} 个',
        f'- IP 记录：{IPRecord.objects.count()} 条',
        '',
        '---',
        'Network Automation · 由本机内嵌服务生成',
    ]
    return JsonResponse({
        'ok': True,
        'filename': f'巡检报告-{now.strftime("%Y%m%d-%H%M%S")}.md',
        'markdown': '\n'.join(lines),
    })
