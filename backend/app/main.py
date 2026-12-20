"""
API サーバーのエントリーポイント。 起動: uvicorn app.main:app --reload

1 つのリクエストは、次の順に通ってレスポンスになる（docs/REQUEST_RESPONSE.md に図解）:

  ① uvicorn          … TCP で受け取った HTTP のバイト列を、ASGI の形（scope/receive/send）にする
  ② ミドルウェア     … request_id 付与 → セキュリティヘッダー → GZip → CORS → Host 確認 → サイズ制限
  ③ ルーティング     … メソッド＋パスで関数を選ぶ（/api/v1/nodes/{node_id} など）
  ④ 依存関数         … DB 接続を借りる → 認証（誰か）→ 認可（権限）
  ⑤ 入力の検証       … パス・クエリ・ヘッダー・JSON ボディを pydantic で検証（ダメなら 422）
  ⑥ ルーター関数     … サービス → SQL
  ⑦ レスポンス整形   … response_model で余計な項目を落として JSON に
  ⑧ 例外             … どこで AppError が起きても {"error": {...}} の JSON に変換
"""
import asyncio
import ipaddress
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import Response

from app.api.exception_handlers import register_exception_handlers
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.logging import setup_logging
from app.db.pool import close_pool, create_pool, get_pool
from app.middleware.body_size import BodySizeLimitMiddleware
from app.middleware.request_context import RequestContextMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware
from app.modules.admin.router import router as admin_router
from app.modules.alarms.router import router as alarms_router
from app.modules.auth.router import router as auth_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.facilities.router import router as facilities_router
from app.modules.links.router import router as links_router
from app.modules.masks.router import router as masks_router
from app.modules.nodes.router import router as nodes_router
from app.modules.telemetry.router import router as telemetry_router
from app.modules.topology.router import router as topology_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_pool()   # 起動時: DB 接続プールを作る
    yield
    await close_pool()    # 終了時: 接続を閉じる


# 機能ごとのルーター（URL とそれを処理する関数の対応表）。/api/v1 の下にまとめて登録する
API_PREFIX = "/api/v1"
API_ROUTERS = (auth_router, dashboard_router, facilities_router, nodes_router, links_router, topology_router,
               telemetry_router, alarms_router, masks_router, admin_router)


def create_app() -> FastAPI:
    s = get_settings()
    setup_logging(s.log_level)
    app = FastAPI(
        title=s.app_name, version="3.0.0", lifespan=lifespan,
        description="携帯網（5G/LTE）の設備・トラフィック・障害を監視する、学習用のネットワーク監視システム API。",
        docs_url=None if s.is_production else "/docs", redoc_url=None if s.is_production else "/redoc",
        openapi_url=None if s.is_production else "/openapi.json",
    )
    # add_middleware は「後から追加したものほど外側」。リクエストは外 → 内、レスポンスは内 → 外の順に通る
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=s.max_body_bytes)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=s.allowed_hosts)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Request-ID", "If-Match",
                                      "If-None-Match", "X-API-Key"],
                       expose_headers=["X-Request-ID", "Retry-After", "ETag", "Location", "X-Total-Count"], max_age=600)
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(SecurityHeadersMiddleware, hsts=s.is_production)
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)

    api = APIRouter(prefix=API_PREFIX)
    for r in API_ROUTERS:
        api.include_router(r)
    app.include_router(api)
    app.include_router(ops)
    return app


# ---------------------------------------------------------------- 運用エンドポイント
ops = APIRouter(tags=["ops"])


@ops.get("/health/live")
async def live():
    """プロセスが生きているか（依存先は見ない）。"""
    return {"status": "ok"}


@ops.get("/health/ready")
async def ready():
    """リクエストを処理できるか（DB に繋がるか）。"""
    try:
        async with asyncio.timeout(2):
            await get_pool().fetchval("SELECT 1")
    except Exception:
        raise AppError(ErrorCode.DB_UNAVAILABLE)
    return {"status": "ok", "db": "ok"}


@ops.get("/metrics", include_in_schema=False)
async def metrics(request: Request):
    """Prometheus 形式のメトリクス（監視システム自体の監視）。"""
    allowed = get_settings().metrics_allowed_ips
    if allowed and request.client:
        ip = ipaddress.ip_address(request.client.host)
        if not any(ip in ipaddress.ip_network(n, strict=False) for n in allowed):
            raise AppError(ErrorCode.PERMISSION_DENIED)
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


app = create_app()
