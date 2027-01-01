"""本机服务安全边界：随机 token 鉴权、Origin/Host 校验、CORS 与 ASGI 校验。

内嵌服务只监听 127.0.0.1 随机端口，桌面壳启动生成高熵 token 并同时传给
后端进程与渲染进程；本机其它进程或恶意网页无法在无 token 的情况下调用 API。
中间件同时支持同步测试客户端与异步 ASGI 事件循环，避免异步视图被同步中间件阻塞。
"""
import hmac
import os
import threading
import time
from urllib.parse import parse_qs

from asgiref.sync import iscoroutinefunction
from django.db import connection
from django.http import JsonResponse
from django.utils.decorators import sync_and_async_middleware

BASE_ALLOWED_ORIGINS = frozenset({
    'naop://app',
    'http://127.0.0.1:5173',
    'http://localhost:5173',
    'http://127.0.0.1:18765',
    'http://localhost:18765',
})
ALLOWED_HOSTS = frozenset({'127.0.0.1', 'localhost'})
TOKEN_HEADER = 'X-NAOP-Token'
STREAM_PATH = '/api/devices/status/stream/'
HEALTH_PATH = '/api/health/'

_last_deny_log = 0.0


def api_token():
    return os.environ.get('NAOP_API_TOKEN') or ''


def allowed_origins():
    origins = set(BASE_ALLOWED_ORIGINS)
    port = os.environ.get('NAOP_PORT')
    if port and port.isdigit():
        origins.add(f'http://127.0.0.1:{port}')
        origins.add(f'http://localhost:{port}')
    return origins


def valid_origin(origin):
    return not origin or origin in allowed_origins()


def valid_token(supplied):
    token = api_token()
    if not token:
        return True
    return bool(supplied) and hmac.compare_digest(str(supplied), token)


def verify_asgi_scope(scope):
    """供 Channels WebSocket 使用的同源 + token 校验。"""
    headers = {k.lower(): v for k, v in scope.get('headers', [])}
    origin = headers.get(b'origin', b'').decode('ascii', errors='ignore')
    if not valid_origin(origin):
        return False
    query = parse_qs(scope.get('query_string', b'').decode('ascii', errors='ignore'))
    supplied = headers.get(b'x-naop-token', b'').decode('ascii', errors='ignore')
    if not supplied:
        supplied = (query.get('token') or [''])[0]
    return valid_token(supplied)


def _audit_deny(action, detail):
    global _last_deny_log
    now = time.time()
    if now - _last_deny_log < 5:
        return
    _last_deny_log = now

    def _write():
        try:
            from app_network_automation.audit import log_operation
            log_operation('security', action, result='denied', detail=detail, level='WARNING')
        except Exception:
            pass
        finally:
            try:
                connection.close()
            except Exception:
                pass

    # 后台线程写审计：既可避免在异步事件循环中同步访问数据库，也不阻塞拒绝响应
    threading.Thread(target=_write, daemon=True).start()


def _deny_response(request, action, detail, error, status):
    _audit_deny(action, detail)
    request._naop_denied = True
    return JsonResponse({'ok': False, 'error': error}, status=status)


def _precheck(request):
    """返回提前拦截响应；放行时返回 None。"""
    path = request.path
    origin = request.headers.get('Origin', '')
    host = (request.headers.get('Host') or '').split(':')[0].lower()

    if host and host not in ALLOWED_HOSTS:
        return _deny_response(request, 'invalid_host', f'拒绝非法 Host: {host[:60]}', '禁止访问的主机', 403)
    if not valid_origin(origin):
        return _deny_response(request, 'invalid_origin', f'拒绝非法 Origin: {origin[:60]}', '禁止的访问来源', 403)

    # 预检请求不携带自定义 token，仅校验来源；实际请求仍强制 token
    if path != HEALTH_PATH and request.method != 'OPTIONS':
        supplied = request.headers.get(TOKEN_HEADER) or (
            request.GET.get('token') if path == STREAM_PATH else ''
        )
        if not valid_token(supplied):
            return _deny_response(request, 'invalid_token', f'拒绝未授权访问 {path[:80]}', '未授权访问', 401)

    if request.method == 'OPTIONS':
        resp = JsonResponse({'ok': True})
        resp['Access-Control-Allow-Methods'] = 'GET, POST, PUT, PATCH, DELETE, OPTIONS'
        resp['Access-Control-Allow-Headers'] = f'Content-Type, {TOKEN_HEADER}'
        resp['Access-Control-Max-Age'] = '600'
        return resp

    # 通过了本机 token 校验，豁免 Django CSRF（API 由 token 保护）
    request._dont_enforce_csrf_checks = True
    return None


def _decorate_response(resp, request):
    origin = request.headers.get('Origin', '')
    if origin and valid_origin(origin):
        resp['Access-Control-Allow-Origin'] = origin
        resp['Vary'] = 'Origin'
    return resp


@sync_and_async_middleware
def NaopSecurityMiddleware(get_response):
    if iscoroutinefunction(get_response):
        async def middleware(request):
            early = _precheck(request)
            if early is not None:
                return _decorate_response(early, request)
            resp = await get_response(request)
            return _decorate_response(resp, request)

        return middleware

    def middleware(request):
        early = _precheck(request)
        if early is not None:
            return _decorate_response(early, request)
        resp = get_response(request)
        return _decorate_response(resp, request)

    return middleware
