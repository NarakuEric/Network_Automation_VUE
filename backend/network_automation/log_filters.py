"""日志脱敏过滤器：屏蔽 SSE / WebSocket 查询参数里的 token，避免写入访问日志与运行日志。"""
import logging
import re

_TOKEN_QS_RE = re.compile(r'([?&]token=)[^&\s"\']+')


class RedactTokenFilter(logging.Filter):
    """把日志消息中的 `token=<值>` 替换为 `token=***`。"""

    def filter(self, record):
        try:
            msg = record.getMessage()
        except Exception:
            return True
        if 'token=' in msg:
            record.msg = _TOKEN_QS_RE.sub(r'\1***', msg)
            record.args = ()
        return True
