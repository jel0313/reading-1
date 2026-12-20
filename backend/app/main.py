"""
アプリケーションのエントリーポイント。ここから読み始めると全体像がつかめる。

起動: uvicorn app.main:app --reload

【この関数がやっていること】
1. lifespan : 起動時に DB プールを作り、終了時に閉じる
2. ミドルウェアの登録（順番に意味がある！下の図参照）
3. 例外ハンドラの登録（エラーを共通形式の JSON にする）
4. ルーター（API のエンドポイント群）の登録
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.exception_handlers import register_exception_handlers
from app.api.routers import auth, health, projects, tasks, users
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.pool import close_pool, create_pool
from app.middleware.body_size import BodySizeLimitMiddleware
from app.middleware.request_context import RequestContextMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- 起動時 ---
    await create_pool()
    yield
    # --- 終了時 ---
    await close_pool()


def create_app() -> FastAPI:
    s = get_settings()
    setup_logging()

    app = FastAPI(
        title=s.app_name,
        version="1.0.0",
        lifespan=lifespan,
        # 本番では API 仕様書を公開しない（攻撃者に地図を渡さない）
        docs_url=None if s.is_production else "/docs",
        redoc_url=None if s.is_production else "/redoc",
        openapi_url=None if s.is_production else "/openapi.json",
    )

    # ------------------------------------------------------------------
    # ミドルウェア: add_middleware は「後から追加したものほど外側」になる。
    # リクエストは外側 → 内側、レスポンスは内側 → 外側の順に通る。
    #
    #   [RequestContext] → [SecurityHeaders] → [CORS] → [TrustedHost] → [BodySize] → ルーター
    #    request_id付与      ヘッダー付与        オリジン確認  Hostヘッダー確認  サイズ制限
    # ------------------------------------------------------------------
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=s.max_body_bytes)
    # Host ヘッダー偽装（Host header injection）対策: 想定したホスト名以外は 400
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=s.allowed_hosts)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,  # "*" にしない。Cookie を使うなら "*" は仕様上も不可
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Requested-With", "X-Request-ID"],
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(SecurityHeadersMiddleware, hsts=s.is_production)
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(projects.router)
    app.include_router(tasks.router)
    return app


app = create_app()
