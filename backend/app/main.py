"""
API サーバーのエントリーポイント。 起動: uvicorn app.main:app --reload

  create_app()
   ├─ lifespan     : DB プール / Redis 接続の作成と破棄
   ├─ ミドルウェア : request_id・ログ・メトリクス → セキュリティヘッダー → GZip → CORS → TrustedHost → サイズ制限
   ├─ 例外ハンドラ : すべてのエラーを {"error": {...}} 形式に
   ├─ ルーター     : /api/v1/... に各モジュールを登録（API バージョニング）
   └─ 運用         : /health/live, /health/ready, /metrics
"""
import asyncio
import ipaddress
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from app.api.deps import maintenance_guard
from app.api.exception_handlers import register_exception_handlers
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.logging import setup_logging
from app.infra.db import close_pool, create_pool, get_pool
from app.infra.redis import close_redis, create_redis, get_redis
from app.infra.tracing import setup_tracing
from app.middleware.body_size import BodySizeLimitMiddleware
from app.middleware.request_context import RequestContextMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.modules import registry  # noqa: F401  イベント購読者・ジョブの登録
from app.modules.admin.router import router as admin_router
from app.modules.auth.oauth import mock_idp_router
from app.modules.auth.router import router as auth_router
from app.modules.cart.router import router as cart_router
from app.modules.catalog.router import router as catalog_router
from app.modules.coupons.router import router as coupons_router
from app.modules.inventory.router import router as inventory_router
from app.modules.notifications.router import router as notifications_router
from app.modules.orders.router import router as orders_router
from app.modules.payments.router import router as payments_router
from app.modules.reviews.router import router as reviews_router
from app.modules.shops.analytics import router as analytics_router
from app.modules.shops.router import router as shops_router
from app.modules.users.router import router as users_router
from app.modules.webhooks.router import router as webhooks_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_pool()
    create_redis()
    yield
    await close_pool()
    await close_redis()


def build_api_router() -> APIRouter:
    # /api/v1 に集約。破壊的変更をするときは /api/v2 を新設し、v1 はしばらく残す（API バージョニング）
    api = APIRouter(prefix="/api/v1", dependencies=[Depends(maintenance_guard)])
    for r in (auth_router, mock_idp_router, users_router, shops_router, analytics_router, catalog_router, inventory_router,
              cart_router, coupons_router, orders_router, payments_router, reviews_router, notifications_router,
              webhooks_router, admin_router):
        api.include_router(r)
    return api


def create_app() -> FastAPI:
    s = get_settings()
    setup_logging(s.log_level)
    app = FastAPI(
        title=s.app_name, version="2.0.0", lifespan=lifespan,
        docs_url=None if s.is_production else "/docs", redoc_url=None if s.is_production else "/redoc",
        openapi_url=None if s.is_production else "/openapi.json",
    )

    # 後から add したものほど外側（リクエストは外→内、レスポンスは内→外の順に通る）
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=s.max_body_bytes, upload_max_bytes=s.max_upload_bytes + 10_000)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=s.allowed_hosts)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Request-ID", "Idempotency-Key",
                                      "If-None-Match", "X-API-Key"],
                       expose_headers=["X-Request-ID", "Retry-After", "ETag", "Idempotent-Replayed"], max_age=600)
    app.add_middleware(GZipMiddleware, minimum_size=1000)  # 1KB 以上のレスポンスを圧縮
    app.add_middleware(SecurityHeadersMiddleware, hsts=s.is_production)
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(build_api_router())
    app.include_router(ops_router)

    if s.storage_backend == "local":  # 開発用: ローカル保存した画像を配信（本番は S3/CDN から直接配信）
        Path(s.storage_local_dir).mkdir(parents=True, exist_ok=True)
        app.mount("/uploads", StaticFiles(directory=s.storage_local_dir), name="uploads")

    setup_tracing(app)
    return app


# ---------------------------------------------------------------- 運用エンドポイント
ops_router = APIRouter(tags=["ops"])


@ops_router.get("/health/live")
async def live():
    """プロセスが生きているか（依存先は見ない）。失敗したらコンテナを再起動する判断に使う。"""
    return {"status": "ok"}


@ops_router.get("/health/ready")
async def ready():
    """リクエストを受けられるか（DB・Redis に繋がるか）。失敗したらロードバランサが振り分けを止める。"""
    checks = {}
    try:
        async with asyncio.timeout(2):
            await get_pool().fetchval("SELECT 1")
        checks["db"] = "ok"
    except Exception:
        checks["db"] = "fail"
    try:
        async with asyncio.timeout(2):
            await get_redis().ping()
        checks["redis"] = "ok"
    except Exception:
        checks["redis"] = "fail"
    if "fail" in checks.values():
        raise AppError(ErrorCode.DEPENDENCY_UNAVAILABLE, details=[checks])
    return {"status": "ok", **checks}


@ops_router.get("/metrics", include_in_schema=False)
async def metrics(request: Request):
    """Prometheus がスクレイプする。社内の監視サーバー以外からは見せない。"""
    allowed = get_settings().metrics_allowed_ips
    if allowed and request.client:
        ip = ipaddress.ip_address(request.client.host)
        if not any(ip in ipaddress.ip_network(n, strict=False) for n in allowed):
            raise AppError(ErrorCode.PERMISSION_DENIED)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


app = create_app()
