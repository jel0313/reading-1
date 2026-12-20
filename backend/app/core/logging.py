"""
ログ設定。

【学習ポイント】
- 本番では JSON 形式で 1 行 1 イベントにすると、ログ基盤（CloudWatch, Datadog 等）で検索しやすい。
- すべてのログに request_id を付けると「このエラーはどのリクエストで起きた？」を追える。
- パスワード・トークンなどの秘密情報は絶対にログに出さない。
"""
import json
import logging
import sys
from datetime import datetime, timezone

from app.core.context import get_request_id


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": get_request_id(),
        }
        # logger.info("...", extra={"extra_fields": {...}}) で追加項目を渡せる
        extra = getattr(record, "extra_fields", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # uvicorn 標準のアクセスログは自前の middleware で出すので抑制
    logging.getLogger("uvicorn.access").disabled = True
