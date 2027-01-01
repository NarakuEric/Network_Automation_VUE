import functools
import re
import threading
import time
from datetime import timedelta
from decimal import Decimal
import logging
logger = logging.getLogger(__name__)
from asgiref.sync import sync_to_async
from django.db import connection
from django.http import JsonResponse
from django.utils import timezone
from ..models import (
    Device, _fmt_dt,
)


def offload(fn):
    """把同步阻塞视图放到独立工作线程执行。

    Django ASGI 默认把所有同步视图放进同一个 thread-sensitive 线程，
    任一 SSH/SNMP 长请求都会阻塞全部 API；加本装饰器后阻塞工作转移到工作线程池，
    请求线程只负责等待结果。
    """
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        def _run():
            try:
                return fn(*args, **kwargs)
            finally:
                try:
                    connection.close()
                except Exception:
                    pass

        return await sync_to_async(_run, thread_sensitive=False)()

    return wrapper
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
    'inUtil', 'outUtil',
}
_COLLECT_LOCKS = {}
_COLLECT_LOCKS_GUARD = threading.Lock()


def index(request):
    """内嵌服务根路径：前端由 Electron 桌面壳加载，此处仅返回服务信息。"""
    return JsonResponse({'ok': True, 'service': 'network_automation', 'mode': 'desktop-embedded'})


def _to_bool(v, default=False):
    """把 'true'/'false'/'1'/'0'/布尔/None 正确转成 bool。"""
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ('1', 'true', 'yes', 'on', 'y', 't'):
            return True
        if s in ('0', 'false', 'no', 'off', 'n', 'f', ''):
            return False
        return default
    return bool(v)


def _safe_text(v):
    """把任意 JSON 字段安全转换为去首尾空白的字符串，非标量一律视为空串。"""
    if v is None or isinstance(v, bool):
        return ''
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (int, float)):
        return str(v).strip()
    return ''


def _safe_int(v, default=None, lo=None, hi=None):
    if v is None or (isinstance(v, str) and not v.strip()):
        return default
    try:
        n = int(str(v).strip())
    except (TypeError, ValueError):
        return default
    if lo is not None and n < lo:
        return default
    if hi is not None and n > hi:
        return default
    return n


def _metric_fail_check(device_id):
    now = time.time()
    with _METRIC_FAIL_LOCK:
        st = _METRIC_FAIL_STATE.get(device_id)
        if not st:
            return False, 0
        skip_until = st.get('skip_until', 0)
        if skip_until > now:
            return True, int(skip_until - now)
        return False, 0


def _metric_fail_on_auth(device):
    now = time.time()
    with _METRIC_FAIL_LOCK:
        st = _METRIC_FAIL_STATE.setdefault(
            device.id, {'count': 0, 'skip_until': 0},
        )
        st['count'] += 1
        if st['count'] >= _METRIC_FAIL_THRESHOLD:
            st['skip_until'] = now + _METRIC_SKIP_SECONDS
            return True, st['count']
        return False, st['count']


def _metric_fail_on_success(device):
    with _METRIC_FAIL_LOCK:
        _METRIC_FAIL_STATE.pop(device.id, None)
    _credential_error_clear(device.id)


_CREDENTIAL_ERRORS = set()


def _credential_error_mark(device_id):
    with _METRIC_FAIL_LOCK:
        _CREDENTIAL_ERRORS.add(device_id)


def _credential_error_clear(device_id):
    with _METRIC_FAIL_LOCK:
        _CREDENTIAL_ERRORS.discard(device_id)


def _is_credential_error(device_id):
    with _METRIC_FAIL_LOCK:
        return device_id in _CREDENTIAL_ERRORS


def _compute_device_status(d):
    now = timezone.now()
    threshold = now - timedelta(seconds=150)

    is_online = (d.monitor_updated is not None
                 and d.monitor_updated >= threshold)

    if not is_online:
        status = 'offline'
    else:
        is_alarm = (
                (d.cpu_usage is not None and d.cpu_usage >= 80) or
                (d.mem_usage is not None and d.mem_usage >= 90) or
                (d.temperature is not None and d.temperature >= 70) or
                d.fan_status == 'err' or
                d.power_status == 'err'
        )
        status = 'alarm' if is_alarm else 'online'

    updated = _fmt_dt(d.monitor_updated)
    return status, updated


def _managed_devices():
    """返回需要真实连接设备的查询集（仅纳管设备）。"""
    return Device.objects.filter(is_managed=True)


def device_to_dict(d):
    """
    将 Device 实例序列化为前端所需的字典结构。

    参数：
        d: Device 实例

    返回：
        dict，字段与前端「设备列表」列一一对应
        新增 has_password —— 是否已设置密码（前端编辑时用于提示）
    """
    status, updated = _compute_device_status(d)
    return {
        'id': d.id,
        'name': d.name,
        'ip': d.ip_address,
        'port': d.port or 22,
        'type': d.device_category,
        'netmiko_type': d.netmiko_type or '',
        'user': d.username,
        'vendor': d.vendor or '待识别',
        'serial': d.serial_number or '—',
        'model': d.model or '—',
        'os': d.os_type or '—',
        'version': d.os_version or '—',
        'status': status,
        'monitor_updated': updated,
        'has_password': bool(d.password_enc),
        'credential_error': _is_credential_error(d.id),
        'is_managed': bool(d.is_managed),
        'is_simulator': bool(d.is_simulator),
    }


def _ip_sort_key(item):
    if hasattr(item, 'ip_address'):
        ip = item.ip_address
    else:
        ip = item

    if not ip:
        return (2, 0, 0, 0, 0)

    try:
        parts = str(ip).split('.')
        if len(parts) == 4:
            nums = [int(p) for p in parts]
            if all(0 <= n <= 255 for n in nums):
                return (0, nums[0], nums[1], nums[2], nums[3])
    except (ValueError, AttributeError, TypeError):
        pass

    return (1, 0, 0, 0, 0)


def _make_device_sort_key(attr):
    def key(d):
        v = getattr(d, attr, None)
        if v is None:
            return (1, '', 0.0)
        if isinstance(v, Decimal):
            return (0, '', float(v))
        if isinstance(v, (int, float)):
            return (0, '', float(v))
        return (0, str(v).lower(), 0.0)

    return key


def _apply_device_sort(devices, sort_field='ip', order='asc'):
    reverse = (order == 'desc')

    if sort_field not in _DEVICE_SORT_MAP:
        sort_field = 'ip'

    if sort_field == 'ip':
        return sorted(devices, key=_ip_sort_key, reverse=reverse)

    if sort_field == 'status':
        def key(d):
            status, _ = _compute_device_status(d)
            order_map = {'online': 0, 'alarm': 1, 'offline': 2}
            return (0, order_map.get(status, 3))

        return sorted(devices, key=key, reverse=reverse)

    attr = _DEVICE_SORT_MAP[sort_field]
    return sorted(devices, key=_make_device_sort_key(attr), reverse=reverse)


def detect_device_source(info):
    """自动判断设备来源与类型：命中 EVE-NG intel 目录视为模拟器，否则按真实设备规则。"""
    from ..simulator_intel import classify_simulator_device
    category, node_id = classify_simulator_device(info)
    if category and node_id:
        return category, True, node_id
    return _guess_real_device_category(info), False, None


def _guess_device_category(info, is_simulator=None):
    """设备类型判断（自动识别来源）：模拟器按 EVE-NG intel 目录，真实设备按厂商/型号特征。"""
    if is_simulator is not False:
        from ..simulator_intel import classify_simulator_device
        category, _ = classify_simulator_device(info)
        if category:
            return category
    return _guess_real_device_category(info)


def _guess_real_device_category(info):
    vendor = (info.get('vendor') or '').lower()
    model = (info.get('model') or '').lower()
    os_type = (info.get('os_type') or '').lower()
    hostname = (info.get('hostname') or '').lower()
    text = f"{vendor} {model} {os_type}"
    if hostname:
        if re.search(r'\b(fw|firewall|sec|sec-gw|usg)\b', hostname) or 'fw' in hostname:
            return 'firewall'
        if re.search(r'\b(sw|switch|swi)\b', hostname) or 'sw' in hostname:
            return 'switch'
        if re.search(r'\b(r|rt|router|gw|gateway|core)\b', hostname) or hostname.startswith('r'):
            return 'router'
        if re.search(r'\b(ac|wlc|controller)\b', hostname):
            return 'ac'


    if 'juniper' in text or 'junos' in text:
        if re.search(r'\b(vmx|vsrx|srx|mx\d+|router)\b', text):
            return 'router'
        if re.search(r'\b(qfx|ex\d+|switch)\b', text):
            return 'switch'

    if 'huawei' in text or 'vrp' in text:
        if re.search(r'\b(ar|ne|me)\d{3,4}\b', model) or 'netengine' in model:
            return 'router'
        if re.search(r'\b(usg|eudemon|secospace|secpath)\d*\b', model) or 'usg' in model:
            return 'firewall'
        if ('airengine' in model and re.search(r'\b(9700|6760|8760|12800)\b',
                                               model)) or 'access controller' in text or 'ac' in model:
            return 'ac'
        if re.search(r'\b(s|ce)\d{4,5}\b', model):
            return 'switch'

    if 'cisco' in text or 'ios' in text:
        if re.search(r'\b(isr|asr|csr|cvr|router)\b', text):
            return 'router'
        if re.search(r'\b(asa|firepower|ftd|fpr|firewall)\b', text):
            return 'firewall'
        if re.search(r'\b(wlc|catalyst 9800|aireos|wireless controller)\b', text):
            return 'ac'
        if re.search(r'\b(catalyst|nexus|switch)\b', text):
            return 'switch'


    features = {
        'firewall': [
            (r'\b(usg|eudemon|secospace|secpath|firewall)\d*\b', 10),
            (r'\b(asa|firepower|ftd|fpr)\b', 10),
            (r'\b(f1000|f5000|f100)\b', 8),
            (r'\b(srx|vsrx|netscreen)\b', 8),
            (r'\b(ruijie|rg-wall)\b', 9),
        ],
        'router': [
            (r'\b(router|gateway)\b', 5),
            (r'\b(ar\d{3,4}|ne\d{2,4}|me\d{2,4}|netengine)\b', 8),
            (r'\b(isr|asr|csr|cvr)\b', 8),
            (r'\b(msr\d{4})\b', 8),
            (r'\b(mx\d{2,4}|vsrx|vmx)\b', 8),
            (r'\b(rsr\d{2,4})\b', 8),
        ],
        'switch': [
            (r'\b(switch|catalyst|nexus|ios xe|ios-xe)\b', 5),
            (r'\b(s\d{4,5}|ce\d{4,5})\b', 8),
            (r'\b(c\d{4}|n\d[0-9]k)\b', 8),
            (r'\b(ex\d{4}|qfx\d{4})\b', 8),
            (r'\b(s\d{4,5}|rg-s)\b', 8),
        ],
        'ac': [
            (r'\b(access controller|wireless controller|wlc)\b', 10),
            (r'\b(ac\d{1,4})\b', 6),
        ],
        'server': [
            (r'\b(server|centos|ubuntu|debian|red hat|windows)\b', 8),
            (r'\b(linux)\b', 4),
        ]
    }

    scores = {k: 0 for k in features.keys()}
    for cat, rules in features.items():
        for pattern, weight in rules:
            if re.search(pattern, text, re.IGNORECASE):
                scores[cat] += weight

    max_score = 0
    best_match = None
    for cat, score in scores.items():
        if score > max_score:
            max_score = score
            best_match = cat

    if max_score > 0:
        return best_match
    if 'linux' in text:
        return 'server'
    if vendor in ('cisco', 'huawei', 'h3c', 'juniper', 'ruijie'):
        return 'switch'

    return 'switch'
