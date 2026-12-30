import threading
import time
import uuid
import logging
logger = logging.getLogger(__name__)
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from ..models import (
    Device,
)
from ..utils import (
    build_topology,
)
from .common import _TOPO_TASKS, _TOPO_TASKS_LOCK, _TOPO_TASK_TTL

def _refresh_node_status(nodes):
    """
    从数据库重新读取设备状态，返回带最新 status 的节点副本（不就地修改缓存）。
    """
    from .common import _compute_device_status
    if not nodes:
        return []

    devices = {d.ip_address: d for d in Device.objects.filter(is_managed=True)}

    out = []
    for n in nodes:
        d = devices.get(n['id'])
        item = dict(n)
        if d:
            item['status'] = _compute_device_status(d)[0]
        out.append(item)
    return out


def _cleanup_old_topo_tasks():
    now = time.time()
    with _TOPO_TASKS_LOCK:
        expired = [
            tid for tid, t in _TOPO_TASKS.items()
            if now - t['started'] > _TOPO_TASK_TTL
        ]
        for tid in expired:
            _TOPO_TASKS.pop(tid, None)


def _run_topo_task(task_id):
    """后台线程：执行一次完整的拓扑采集（不阻塞 HTTP 请求）"""
    try:
        data = build_topology(force=True)
        result = {
            'nodes': data.get('nodes', []),
            'links': data.get('links', []),
            'device_neighbors': data.get('device_neighbors', {}),
        }
        with _TOPO_TASKS_LOCK:
            t = _TOPO_TASKS.get(task_id)
            if t:
                t.update({
                    'status': 'done',
                    'finished': time.time(),
                    'result': result,
                })
    except Exception as e:
        logger.info(f'[topo-task] 采集失败: {e}')
        with _TOPO_TASKS_LOCK:
            t = _TOPO_TASKS.get(task_id)
            if t:
                t.update({
                    'status': 'error',
                    'finished': time.time(),
                    'error': str(e),
                })


@require_http_methods(['GET'])
def api_lldp_topology(request):
    force = request.GET.get('force') == '1'

    if force:
        from ..audit import log_operation
        log_operation('topology', 'topology_fetch', detail='触发拓扑采集')
        _cleanup_old_topo_tasks()

        with _TOPO_TASKS_LOCK:
            for tid, t in _TOPO_TASKS.items():
                if t['status'] == 'running':
                    return JsonResponse({
                        'ok': True,
                        'async': True,
                        'task_id': tid,
                        'status': 'running',
                        'started': t['started'],
                    })

            task_id = str(uuid.uuid4())
            _TOPO_TASKS[task_id] = {
                'status': 'running',
                'started': time.time(),
                'finished': None,
                'error': None,
                'result': None,
            }

        threading.Thread(
            target=_run_topo_task, args=(task_id,), daemon=True
        ).start()

        return JsonResponse({
            'ok': True,
            'async': True,
            'task_id': task_id,
            'status': 'running',
            'started': _TOPO_TASKS[task_id]['started'],
        })

    try:
        data = build_topology(force=False)
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)

    nodes = _refresh_node_status(data['nodes'])

    current_ips = set(Device.objects.filter(is_managed=True).values_list('ip_address', flat=True))

    nodes = [n for n in nodes if n.get('ip') in current_ips]
    links = [l for l in data['links'] if l.get('source') in current_ips and l.get('target') in current_ips]

    filtered_neighbors = {}
    for k, v in data.get('device_neighbors', {}).items():
        if k in current_ips:
            filtered_neighbors[k] = v

    return JsonResponse({
        'ok': True,
        'nodes': nodes,
        'links': links,
        'device_neighbors': filtered_neighbors,
    })


@require_http_methods(['GET'])
def api_lldp_topology_status(request):
    _cleanup_old_topo_tasks()

    task_id = request.GET.get('task_id')
    if not task_id:
        return JsonResponse({'ok': False, 'error': '缺少 task_id'}, status=400)

    with _TOPO_TASKS_LOCK:
        t = _TOPO_TASKS.get(task_id)
        if t:
            status = t['status']
            started = t['started']
            finished = t['finished']
            error = t['error']
            result = t.get('result') or {}
        else:
            status = started = finished = error = None
            result = {}

    if status is None:
        return JsonResponse({'ok': False, 'error': '任务不存在或已过期'}, status=404)

    if status == 'running':
        return JsonResponse({
            'ok': True,
            'status': 'running',
            'elapsed': int(time.time() - started),
        })

    if status == 'error':
        return JsonResponse({
            'ok': True,
            'status': 'error',
            'error': error or '未知错误',
            'elapsed': int((finished or time.time()) - started),
        })

    result = t.get('result') or {}
    nodes = _refresh_node_status(result.get('nodes', []))

    current_ips = set(Device.objects.filter(is_managed=True).values_list('ip_address', flat=True))
    nodes = [n for n in nodes if n.get('ip') in current_ips]

    links = result.get('links', [])
    links = [l for l in links if l.get('source') in current_ips and l.get('target') in current_ips]

    device_neighbors = result.get('device_neighbors', {})
    filtered_neighbors = {}
    for k, v in device_neighbors.items():
        if k in current_ips:
            filtered_neighbors[k] = v

    return JsonResponse({
        'ok': True,
        'status': 'done',
        'elapsed': int((finished or time.time()) - started),
        'nodes': nodes,
        'links': links,
        'device_neighbors': filtered_neighbors,
    })
