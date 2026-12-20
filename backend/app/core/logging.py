"""
構造化（JSON）ログ。

- 1 行 = 1 イベントの JSON にすると、ログ基盤で `status:500 AND path:/api/v1/orders` のように検索できる。
- request_id と trace_id（OpenTelemetry）を全ログに付け、1 リクエストの処理を横断して追えるようにする。
- 秘密情報（パスワード・トークン）は絶対にログに出さない。
"""
import json
import logging
import sys
from datetime import datetime, timezone

from app.core.context import get_request_id


def _trace_id() -> str | None:
    try:
        from opentelemetry import trace

        ctx = trace.get_current_span().get_span_context()
        return format(ctx.trace_id, "032x") if ctx.is_valid else None
    except Exception:  # pragma: no cover
        return None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": get_request_id(),
        }
        if tid := _trace_id():
            payload["trace_id"] = tid
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("httpx").setLevel(logging.WARNING)
