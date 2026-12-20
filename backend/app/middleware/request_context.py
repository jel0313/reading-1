"""
リクエスト ID 付与・アクセスログ・想定外例外の最終キャッチを行うミドルウェア。

【ミドルウェアとは】
- すべてのリクエスト/レスポンスの「前後」に共通処理を挟む仕組み。玉ねぎの皮のように重なる。
  （docs/ARCHITECTURE.md に図あり）
- call_next(request) の前がリクエスト前処理、後がレスポンス後処理。

【なぜここで Exception を捕まえるのか】
- FastAPI の @app.exception_handler(Exception) は Starlette の一番外側
  (ServerErrorMiddleware) で処理されるため、自前のミドルウェア（セキュリティヘッダー等）を
  通らずにレスポンスが返ってしまう。ここで捕まえると、500 エラーにも
  request_id やセキュリティヘッダーが付く。
"""
import logging
import re
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.context import request_id_var
from app.core.errors import ErrorCode
from app.api.exception_handlers import error_json

logger = logging.getLogger("app.access")

# 外部から渡された X-Request-ID はそのまま信用しない（ログインジェクション対策で形式を制限）
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9\-_.]{1,64}$")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                # ここに来るのは「どの例外ハンドラにも拾われなかった＝想定外のバグ」
                # スタックトレースはログにだけ出し、クライアントには一般的なメッセージだけ返す
                logger.exception("unhandled error")
                response = error_json(ErrorCode.INTERNAL_ERROR)
            response.headers["X-Request-ID"] = request_id
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            logger.info(
                "%s %s %s",
                request.method,
                request.url.path,
                response.status_code,
                extra={
                    "extra_fields": {
                        "method": request.method,
                        "path": request.url.path,  # クエリ文字列はトークン等を含みうるので出さない
                        "status": response.status_code,
                        "duration_ms": elapsed_ms,
                    }
                },
            )
            return response
        finally:
            request_id_var.reset(token)
