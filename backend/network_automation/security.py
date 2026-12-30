"""本机服务安全边界：随机 token 鉴权、Origin/Host 校验、CORS 与 ASGI 校验。

内嵌服务只监听 127.0.0.1 随机端口，桌面壳启动生成高熵 token 并同时传给
后端进程与渲染进程；本机其它进程或恶意网页无法在无 token 的情况下调用 API。
"""
import hmac
import os
from urllib.parse import parse_qs

from django.http import JsonResponse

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


class NaopSecurityMiddleware:
    """统一拦截本机 API 请求，阻止 DNS rebinding / 跨站与未授权调用。"""

    _last_deny_log = 0.0

    def __init__(self, get_response):
        self.get_response = get_response

    def _audit_deny(self, action, detail):
        import time
        now = time.time()
        if now - NaopSecurityMiddleware._last_deny_log < 5:
            return
        NaopSecurityMiddleware._last_deny_log = now
        try:
            from app_network_automation.audit import log_operation
            log_operation('security', action, result='denied', detail=detail, level='WARNING')
        except Exception:
            pass

    def __call__(self, request):
        path = request.path
        origin = request.headers.get('Origin', '')
        host = (request.headers.get('Host') or '').split(':')[0].lower()

        if host and host not in ALLOWED_HOSTS:
            self._audit_deny('invalid_host', f'拒绝非法 Host: {host[:60]}')
            return JsonResponse({'ok': False, 'error': '禁止访问的主机'}, status=403)
        if not valid_origin(origin):
            self._audit_deny('invalid_origin', f'拒绝非法 Origin: {origin[:60]}')
            return JsonResponse({'ok': False, 'error': '禁止的访问来源'}, status=403)

        # 预检请求不携带自定义 token，仅校验来源；实际请求仍强制 token
        if path != HEALTH_PATH and request.method != 'OPTIONS':
            supplied = request.headers.get(TOKEN_HEADER) or (
                request.GET.get('token') if path == STREAM_PATH else ''
            )
            if not valid_token(supplied):
                self._audit_deny('invalid_token', f'拒绝未授权访问 {path[:80]}')
                return JsonResponse({'ok': False, 'error': '未授权访问'}, status=401)

        if request.method == 'OPTIONS':
            resp = JsonResponse({'ok': True})
            resp['Access-Control-Allow-Methods'] = 'GET, POST, PUT, PATCH, DELETE, OPTIONS'
            resp['Access-Control-Allow-Headers'] = f'Content-Type, {TOKEN_HEADER}'
            resp['Access-Control-Max-Age'] = '600'
        else:
            # 通过了本机 token 校验，豁免 Django CSRF（API 由 token 保护）
            request._dont_enforce_csrf_checks = True
            resp = self.get_response(request)

        if origin and valid_origin(origin):
            resp['Access-Control-Allow-Origin'] = origin
            resp['Vary'] = 'Origin'
        return resp
