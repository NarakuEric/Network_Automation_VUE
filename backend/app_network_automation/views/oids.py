import json
import logging
logger = logging.getLogger(__name__)
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from ..models import (
    OidTemplate,
)
def is_valid_oid(oid):
    """校验 SNMP OID 为合法的数字点分格式，且首段不超过 2、次段不超过 39。"""
    import re
    s = str(oid or '').strip().lstrip('.')
    if not re.match(r'^\d+(?:\.\d+)+$', s):
        return False
    parts = [int(p) for p in s.split('.')]
    return len(parts) >= 2 and parts[0] <= 2 and (parts[0] < 2 or parts[1] <= 39)


@require_http_methods(['GET'])
def api_oid_list(request):
    qs = OidTemplate.objects.all()
    return JsonResponse({
        'ok': True,
        'oids': [o.to_dict() for o in qs],
    })


@require_http_methods(['POST'])
def api_oid_add(request):
    from .common import _to_bool
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    name = (body.get('name') or '').strip()
    oid = (body.get('oid') or '').strip()
    if not name or not oid:
        return JsonResponse({'ok': False, 'error': '名称和 OID 必填'}, status=400)
    if not is_valid_oid(oid):
        return JsonResponse({'ok': False, 'error': 'OID 格式无效（需为数字点分形式）'}, status=400)

    valid_vendors = [c[0] for c in OidTemplate.VENDORS]
    vendor = (body.get('vendor') or '').strip()
    if vendor not in valid_vendors:
        return JsonResponse({'ok': False, 'error': '厂商无效'}, status=400)

    o = OidTemplate.objects.create(
        name=name,
        oid=oid,
        vendor=vendor,
        category=(body.get('category') or '').strip(),
        description=(body.get('description') or '').strip(),
        enabled=_to_bool(body.get('enabled'), True),
    )
    return JsonResponse({'ok': True, 'oid': o.to_dict()})


@require_http_methods(['POST'])
def api_oid_update(request, pk):
    from .common import _to_bool
    try:
        o = OidTemplate.objects.get(id=pk)
    except OidTemplate.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'OID 记录不存在'}, status=404)

    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    if 'name' in body:        o.name = (body['name'] or '').strip()
    if 'oid' in body:
        oid = (body['oid'] or '').strip()
        if not is_valid_oid(oid):
            return JsonResponse({'ok': False, 'error': 'OID 格式无效（需为数字点分形式）'}, status=400)
        o.oid = oid
    if 'vendor' in body:
        valid_vendors = [c[0] for c in OidTemplate.VENDORS]
        v = (body['vendor'] or '').strip()
        if v in valid_vendors:
            o.vendor = v
    if 'category' in body:    o.category = (body['category'] or '').strip()
    if 'description' in body: o.description = (body['description'] or '').strip()
    if 'enabled' in body:     o.enabled = _to_bool(body['enabled'])
    o.save()

    return JsonResponse({'ok': True, 'oid': o.to_dict()})


@require_http_methods(['POST'])
def api_oid_delete(request):
    """POST /api/oids/delete/ —— 批量删除 OID 记录。"""
    try:
        body = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({'ok': False, 'error': '请求格式错误'}, status=400)

    ids = body.get('ids') or []
    if not isinstance(ids, list) or not ids:
        return JsonResponse({'ok': False, 'error': '未指定要删除的记录'}, status=400)

    deleted, _ = OidTemplate.objects.filter(id__in=ids).delete()
    return JsonResponse({'ok': True, 'deleted': deleted})
