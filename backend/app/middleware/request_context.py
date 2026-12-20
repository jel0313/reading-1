"""
リクエスト ID・アクセスログ・メトリクス・想定外例外の最終キャッチ。

一番外側に置くミドルウェア。ここで例外を捕まえることで、500 エラーにも
request_id とセキュリティヘッダーが付く（FastAPI 標準の 500 ハンドラは自前ミドルウェアの外側で動くため）。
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
from app.core.exception_handlers import error_json
from app.infra.metrics import HTTP_LATENCY, HTTP_REQUESTS

logger = logging.getLogger("app.access")
_VALID_ID = re.compile(r"^[A-Za-z0-9\-_.]{1,64}$")  # 外部から来た ID はログインジェクション対策で形式を制限


def _route_template(request: Request) -> str:
    # メトリクスのラベルには /products/123 ではなく /products/{product_id} を使う（種類が無限に増えないように）
    route = getattr(request.scope.get("route"), "path", None)
    if route is None:
        return "unmatched"
    # include_router したルーターのパスは prefix を含まないことがあるので補う
    if request.url.path.startswith("/api/v1") and not route.startswith("/api/v1"):
        route = "/api/v1" + route
    return route


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if _VALID_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            try:
                response = await call_next(request)
            except Exception:
                logger.exception("unhandled error")
                response = error_json(ErrorCode.INTERNAL_ERROR)
            elapsed = time.perf_counter() - start
            route = _route_template(request)
            response.headers["X-Request-ID"] = rid
            if route not in ("/metrics", "/health/live", "/health/ready"):
                HTTP_REQUESTS.labels(request.method, route, str(response.status_code)).inc()
                HTTP_LATENCY.labels(request.method, route).observe(elapsed)
                logger.info("%s %s %s", request.method, request.url.path, response.status_code, extra={"extra_fields": {
                    "method": request.method, "path": request.url.path, "route": route,
                    "status": response.status_code, "duration_ms": round(elapsed * 1000, 1)}})
            return response
        finally:
            request_id_var.reset(token)
