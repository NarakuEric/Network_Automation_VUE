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


def _save_backup_to_disk(device, backup_type, filename, content, note=''):
    try:
        content_bytes = content.encode('utf-8')
        sha = hashlib.sha256(content_bytes).hexdigest()

        subdir = Path(settings.MEDIA_ROOT) / 'backups' / str(device.id) / backup_type
        subdir.mkdir(parents=True, exist_ok=True)

        safe_name = re.sub(r'[^\w\.\-]', '_', filename)
        filepath = subdir / safe_name
        filepath.write_bytes(content_bytes)

        rel_path = str(filepath.relative_to(settings.MEDIA_ROOT))

        rec = BackupRecord.objects.create(
            device=device,
            backup_type=backup_type,
            filename=safe_name,
            filepath=rel_path,
            size=len(content_bytes),
            sha256=sha,
            note=note[:200] if note else '',
        )
        return rec
    except Exception as e:
        print(f'[backup-save] 持久化失败: {e}')
        return None


def _read_backup_content(rec):
    """读取备份记录的文本内容"""
    p = Path(settings.MEDIA_ROOT) / rec.filepath
    if not p.exists():
        return None
    try:
        return p.read_text(encoding='utf-8', errors='replace')
    except Exception as e:
        print(f'[backup-read] 读取失败: {e}')
        return None


def _delete_backup_file(rec):
    """删除磁盘文件（用于记录删除时清理）"""
    try:
        p = Path(settings.MEDIA_ROOT) / rec.filepath
        if p.exists():
            p.unlink()
    except Exception as e:
        print(f'[backup-del] 删除失败: {e}')


@csrf_exempt
@require_http_methods(['POST'])
def api_backup_run(request):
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
        filename, content = backup_device_config(device)
    except Exception as e:
        code, msg = classify_connect_error(e)
        return JsonResponse({'ok': False, 'error': msg, 'code': code}, status=400)

    rec = _save_backup_to_disk(
        device=device,
        backup_type='config',
        filename=filename,
        content=content,
        note='手动备份',
    )
    if rec is None:
        return JsonResponse(
            {'ok': False, 'error': '备份写入磁盘失败，请检查磁盘空间/权限'},
            status=500,
        )

    return JsonResponse({
        'ok': True,
        'filename': filename,
        'content': content,
        'size': len(content.encode('utf-8')),
    })


@require_http_methods(['GET'])
def api_backup_list(request):
    device_id = request.GET.get('device_id')
    if not device_id:
        return JsonResponse({'ok': False, 'error': '缺少 device_id'}, status=400)

    qs = BackupRecord.objects.filter(device_id=device_id).select_related('device')

    btype = request.GET.get('type')
    if btype in ('config', 'collect'):
        qs = qs.filter(backup_type=btype)

    qs = qs.order_by('-created_at')
    total = qs.count()

    try:
        page = max(1, int(request.GET.get('page') or 1))
        size = min(200, max(1, int(request.GET.get('size') or 100)))
    except (TypeError, ValueError):
        page, size = 1, 100

    start = (page - 1) * size
    recs = qs[start:start + size]

    return JsonResponse({
        'ok': True,
        'total': total,
        'page': page,
        'size': size,
        'records': [r.to_dict() for r in recs],
    })


@require_http_methods(['GET'])
def api_backup_detail(request, backup_id):
    """
    GET /api/backups/<id>/

    返回备份内容（用于查看）。
    """
    try:
        rec = BackupRecord.objects.get(id=backup_id)
    except BackupRecord.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '备份不存在'}, status=404)

    content = _read_backup_content(rec)
    if content is None:
        return JsonResponse({'ok': False, 'error': '备份文件丢失或不可读'}, status=404)

    return JsonResponse({
        'ok': True,
        'record': rec.to_dict(),
        'content': content,
    })


@require_http_methods(['GET'])
def api_backup_download(request, backup_id):
    """下载单个备份文件。"""
    from django.http import FileResponse

    try:
        rec = BackupRecord.objects.get(id=backup_id)
    except BackupRecord.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '备份不存在'}, status=404)

    p = Path(settings.MEDIA_ROOT) / rec.filepath
    if not p.exists():
        return JsonResponse({'ok': False, 'error': '备份文件丢失'}, status=404)

    return FileResponse(
        open(p, 'rb'),
        as_attachment=True,
        filename=rec.filename,
    )


@csrf_exempt
@require_http_methods(['POST'])
def api_backup_delete(request):
    """POST /api/backups/delete/ —— 批量删除备份（同时删磁盘文件）"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的记录'}, status=400)

    recs = list(BackupRecord.objects.filter(id__in=ids))
    count = len(recs)
    for r in recs:
        _delete_backup_file(r)

    BackupRecord.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': count})


@require_http_methods(['GET'])
def api_backup_diff(request, id1, id2):
    try:
        r1 = BackupRecord.objects.get(id=id1)
        r2 = BackupRecord.objects.get(id=id2)
    except BackupRecord.DoesNotExist:
        return JsonResponse({'ok': False, 'error': '备份不存在'}, status=404)

    if r1.device_id != r2.device_id:
        return JsonResponse({'ok': False, 'error': '只能对比同一设备的备份'}, status=400)

    c1 = _read_backup_content(r1)
    c2 = _read_backup_content(r2)
    if c1 is None or c2 is None:
        return JsonResponse({'ok': False, 'error': '备份文件丢失'}, status=404)

    if r1.created_at <= r2.created_at:
        older, newer = r1, r2
        c_old, c_new = c1, c2
    else:
        older, newer = r2, r1
        c_old, c_new = c2, c1

    return JsonResponse({
        'ok': True,
        'from': {'id': older.id, 'time': older.created_at.strftime('%Y-%m-%d %H:%M:%S'), 'size': older.size},
        'to': {'id': newer.id, 'time': newer.created_at.strftime('%Y-%m-%d %H:%M:%S'), 'size': newer.size},
        'old_content': c_old,
        'new_content': c_new,
    })
