import json
import socket
import logging
logger = logging.getLogger(__name__)
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from .common import offload, _safe_text
from ..utils import (
    snmp_query,
    icmp_ping,
    tcp_port_probe,
    icmp_traceroute,
    ssh_probe,
    telnet_probe,
)
@require_http_methods(['POST'])
@offload
def api_snmp_get(request):
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ip = _safe_text(body.get('ip'))
    oid = _safe_text(body.get('oid'))
    version = (body.get('version') or '2c').strip()
    operation = (body.get('operation') or 'get').strip().lower()

    if not ip or not oid:
        return JsonResponse({'ok': False, 'error': 'IP 和 OID 必填'}, status=400)

    from .oids import is_valid_oid
    import ipaddress
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        return JsonResponse({'ok': False, 'error': '目标 IP 格式无效'}, status=400)
    if not is_valid_oid(oid):
        return JsonResponse({'ok': False, 'error': 'OID 格式无效'}, status=400)

    if version not in ('1', '2c', '3'):
        return JsonResponse({'ok': False, 'error': 'SNMP 版本无效'}, status=400)

    if operation not in ('get', 'getnext', 'walk'):
        return JsonResponse({'ok': False, 'error': '操作类型无效'}, status=400)

    kwargs = {'version': version, 'operation': operation}

    if version == '3':
        kwargs['v3_user'] = _safe_text(body.get('v3_user'))
        kwargs['v3_level'] = (body.get('v3_level') or 'noAuthNoPriv').strip()
        kwargs['v3_auth_proto'] = (body.get('v3_auth_proto') or 'MD5').strip()
        kwargs['v3_auth_pass'] = body.get('v3_auth_pass') or ''
        kwargs['v3_priv_proto'] = (body.get('v3_priv_proto') or 'DES').strip()
        kwargs['v3_priv_pass'] = body.get('v3_priv_pass') or ''

        if not kwargs['v3_user']:
            return JsonResponse({'ok': False, 'error': 'v3 用户名必填'}, status=400)

        lvl = kwargs['v3_level']
        if lvl in ('authNoPriv', 'authPriv') and not kwargs['v3_auth_pass']:
            return JsonResponse({'ok': False, 'error': 'v3 认证密码必填'}, status=400)
        if lvl == 'authPriv' and not kwargs['v3_priv_pass']:
            return JsonResponse({'ok': False, 'error': 'v3 加密密码必填'}, status=400)
    else:
        community = _safe_text(body.get('community'))
        if not community:
            return JsonResponse({'ok': False, 'error': '团体名必填'}, status=400)
        kwargs['community'] = community

    try:
        result = snmp_query(ip, oid, **kwargs)
    except Exception as e:
        return JsonResponse({'ok': False, 'error': f'服务端异常：{e}'}, status=500)

    return JsonResponse(result)


@require_http_methods(['POST'])
@offload
def api_icmp_ping(request):
    """POST /api/icmp/ping/ —— ICMP ping 测试。"""
    from .common import _safe_int
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = _safe_text(body.get('host'))
    count = body.get('count', 4)
    timeout_ms = body.get('timeout', 1000)
    size = body.get('size', 56)

    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    count = _safe_int(count, default=None, lo=1, hi=20)
    timeout_ms = _safe_int(timeout_ms, default=None, lo=100, hi=30000)
    size = _safe_int(size, default=None, lo=8, hi=65500)
    if count is None or timeout_ms is None or size is None:
        return JsonResponse(
            {'ok': False, 'error': '参数范围无效（count 1~20，timeout 100~30000，size 8~65500）'},
            status=400,
        )

    return JsonResponse(icmp_ping(host, count=count,
                                  timeout_ms=timeout_ms, size=size))


@require_http_methods(['POST'])
@offload
def api_tcp_probe(request):
    """POST /api/net/tcp/ —— TCP 端口探测。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = _safe_text(body.get('host'))
    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    ports = body.get('ports') or '22'
    try:
        timeout_ms = int(body.get('timeout') or 2000)
    except (TypeError, ValueError):
        timeout_ms = 2000

    grab_banner = bool(body.get('grab_banner', True))

    return JsonResponse(tcp_port_probe(
        host, ports, timeout_ms=timeout_ms, grab_banner=grab_banner,
    ))


@require_http_methods(['POST'])
@offload
def api_traceroute(request):
    """POST /api/net/traceroute/ —— 路由追踪。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = _safe_text(body.get('host'))
    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    try:
        max_hops = int(body.get('max_hops') or 30)
        timeout_ms = int(body.get('timeout') or 2000)
    except (TypeError, ValueError):
        max_hops, timeout_ms = 30, 2000

    return JsonResponse(icmp_traceroute(host, max_hops=max_hops,
                                        timeout_ms=timeout_ms))


@require_http_methods(['POST'])
@offload
def api_ssh_probe(request):
    """POST /api/net/ssh/ —— SSH 服务测试。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = _safe_text(body.get('host'))
    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    try:
        port = int(body.get('port') or 22)
        timeout_ms = int(body.get('timeout') or 5000)
    except (TypeError, ValueError):
        port, timeout_ms = 22, 5000

    return JsonResponse(ssh_probe(host, port=port, timeout_ms=timeout_ms))


@require_http_methods(['POST'])
@offload
def api_telnet_probe(request):
    """POST /api/net/telnet/ —— Telnet 服务测试。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    host = _safe_text(body.get('host'))
    if not host:
        return JsonResponse({'ok': False, 'error': '请输入目标地址'}, status=400)

    try:
        port = int(body.get('port') or 23)
        timeout_ms = int(body.get('timeout') or 5000)
    except (TypeError, ValueError):
        port, timeout_ms = 23, 5000

    return JsonResponse(telnet_probe(host, port=port, timeout_ms=timeout_ms))


def _probe_device_alive(device, timeout=3):
    if not device.ip_address:
        return False

    port = device.port or 22
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        rc = s.connect_ex((device.ip_address, port))
        if rc != 0:
            return False

        try:
            s.settimeout(1.5)
            banner = s.recv(256)
            return banner.startswith(b'SSH-')
        except socket.timeout:
            return True
    except Exception:
        return False
    finally:
        try:
            s.shutdown(socket.SHUT_WR)
        except Exception:
            pass
        try:
            s.close()
        except Exception:
            pass
