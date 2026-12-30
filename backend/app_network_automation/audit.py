"""操作审计与日志脱敏：只落摘要与脱敏信息，不记录命令全文与设备原始回显。"""
import logging
import re

logger = logging.getLogger(__name__)

# 敏感字段赋值（password=xxx、token: xxx、secret=xxx 等）
_SECRET_KV = re.compile(
    r'((?:pass(?:word|wd)?|pwd|token|secret|api[_-]?key|encryption[_-]?key|authorization)\s*[:=]\s*)'
    r'([^\s,;]+)',
    re.IGNORECASE,
)
# Fernet 密钥 / 长 base64 密文
_LONG_B64 = re.compile(r'\b[A-Za-z0-9_\-]{43,}={0,2}\b')


def sanitize_text(text, max_len=500):
    """脱敏并截断摘要，避免密码、token、密文进入日志。"""
    s = str(text or '').replace('\r', ' ').replace('\n', ' ')
    s = _SECRET_KV.sub(r'\1***', s)
    s = _LONG_B64.sub('***', s)
    s = re.sub(r'\s+', ' ', s).strip()
    if len(s) > max_len:
        s = s[:max_len] + '…'
    return s


def command_summary(command):
    """命令摘要：只保留首个命令词与参数个数，绝不记录完整命令与参数值。"""
    s = str(command or '').strip()
    if not s:
        return ''
    parts = s.split()
    head = parts[0][:40]
    return head if len(parts) == 1 else f'{head} …(+{min(len(parts) - 1, 99)} 参数)'


def log_operation(category, action, result='success', detail='', device=None,
                  device_name='', device_ip='', duration_ms=None, level='INFO'):
    """写入一条结构化操作审计，并同步输出到运行日志。"""
    from .models import OperationLog

    name = str(device_name or (device.name if device else '') or '')[:100]
    ip = str(device_ip or (device.ip_address if device else '') or '')[:64]
    clean_detail = sanitize_text(detail)
    if level not in ('INFO', 'WARNING', 'ERROR'):
        level = 'INFO'
    if result not in ('success', 'failure', 'denied'):
        result = 'success'
    try:
        OperationLog.objects.create(
            category=category, action=action, level=level, result=result,
            device=device if device and device.pk else None,
            device_name=name, device_ip=ip, duration_ms=duration_ms,
            detail=clean_detail,
        )
    except Exception as e:
        logger.warning('[audit] 写入审计失败: %s', sanitize_text(e, 120))

    prefix = f'[AUDIT][{category}/{action}][{result}]'
    target = f' {name}({ip})' if name or ip else ''
    extra = f' {clean_detail}' if clean_detail else ''
    msg = f'{prefix}{target}{extra}'
    if level == 'ERROR':
        logger.error(msg)
    elif level == 'WARNING':
        logger.warning(msg)
    else:
        logger.info(msg)


def prune_operation_logs(max_days=30, max_rows=5000):
    """审计表保留策略：30 天或最新 5000 条，超出即清理。"""
    from datetime import timedelta
    from django.utils import timezone
    from .models import OperationLog

    cutoff = timezone.now() - timedelta(days=max_days)
    deleted = OperationLog.objects.filter(created_at__lt=cutoff).delete()[0]
    # SQLite 上用主键倒序保留最新 max_rows 条
    ids = list(OperationLog.objects.order_by('-id').values_list('id', flat=True)[max_rows:])
    if ids:
        # 分批删除，避免单条 SQL 变量过多
        for i in range(0, len(ids), 500):
            deleted += OperationLog.objects.filter(id__in=ids[i:i + 500]).delete()[0]
    return deleted
