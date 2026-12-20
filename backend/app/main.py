"""
API サーバーのエントリーポイント。 起動: uvicorn app.main:app --reload

1 つのリクエストは、次の順に通ってレスポンスになる（docs/REQUEST_RESPONSE.md に図解）:

  ① uvicorn          … TCP で受け取った HTTP のバイト列を、ASGI の形（scope/receive/send）にする
  ② ミドルウェア     … request_id 付与 → セキュリティヘッダー → GZip → CORS → Host 確認 → サイズ制限
  ③ ルーティング     … メソッド＋パスで関数を選ぶ（/api/v1/nodes/{node_id} など）
  ④ 依存関数         … DB 接続を借りる → 認証（誰か）→ 認可（権限）
  ⑤ 入力の検証       … パス・クエリ・ヘッダー・JSON ボディを pydantic で検証（ダメなら 422）
  ⑥ コントローラー   … app/controllers/*_controller.py。サービスを呼ぶ
  ⑦ サービス         … app/services/*_service.py。業務のルール・トランザクション。リポジトリを呼ぶ
  ⑧ リポジトリ       … app/repositories/*_repository.py。SQL を実行して、結果をモデル（app/models）に詰める
  ⑨ レスポンス整形   … response_model（app/schemas）の形にして、余計な項目を落として JSON に
  ⑩ 例外             … どこで AppError が起きても {"error": {...}} の JSON に変換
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

from app.controllers.admin_controller import router as admin_router
from app.controllers.alarm_controller import router as alarm_router
from app.controllers.auth_controller import router as auth_router
from app.controllers.dashboard_controller import router as dashboard_router
from app.controllers.facility_controller import router as facility_router
from app.controllers.link_controller import router as link_router
from app.controllers.mask_controller import router as mask_router
from app.controllers.node_controller import router as node_router
from app.controllers.telemetry_controller import router as telemetry_router
from app.controllers.topology_controller import router as topology_router
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.exception_handlers import register_exception_handlers
from app.core.logging import setup_logging
from app.db.pool import close_pool, create_pool, get_pool
from app.middleware.body_size import BodySizeLimitMiddleware
from app.middleware.request_context import RequestContextMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    await create_pool()   # 起動時: DB 接続プールを作る
    yield
    await close_pool()    # 終了時: 接続を閉じる


API_PREFIX = "/api/v1"   # すべての業務 API の URL の頭に付く（/api/v1/nodes など）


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

    # ------------------------------------------------------------ ルーティング（URL → コントローラー）
    # リクエストの URL を見て、どのファイルの関数（コントローラー）が処理するかをここで決める。
    # 各ファイルの中では @router.get("/nodes/{node_id}") のように、1 つの URL に 1 つの関数を書いている。
    # 例: GET /api/v1/nodes/22 → node_router → app/controllers/node_controller.py の get_node()
    #     → app/services/node_service.py の get_detail() → app/repositories/node_repository.py の find_by_id()
    # どの機能も同じ順に処理が進む（層の役割は app/controllers・services・repositories・models・schemas の __init__.py）:
    #   コントローラー（HTTP）→ サービス（業務のルール）→ リポジトリ（SQL）→ PostgreSQL

    # 認証: POST /auth/login, /auth/refresh, /auth/logout, /auth/password, GET /auth/me
    #   → app/controllers/auth_controller.py
    app.include_router(auth_router, prefix=API_PREFIX)

    # ダッシュボード: GET /dashboard
    #   → app/controllers/dashboard_controller.py
    app.include_router(dashboard_router, prefix=API_PREFIX)

    # エリア・局舎: GET/POST /areas, PATCH/DELETE /areas/{id}, GET/POST /sites, GET/PATCH/DELETE /sites/{id}
    #   → app/controllers/facility_controller.py
    app.include_router(facility_router, prefix=API_PREFIX)

    # ノード・インターフェース: GET/POST /nodes, POST /nodes/bulk, GET/PATCH/DELETE /nodes/{id},
    #   GET/POST /nodes/{id}/interfaces, PATCH/DELETE /interfaces/{id}
    #   → app/controllers/node_controller.py
    app.include_router(node_router, prefix=API_PREFIX)

    # リンク: GET /link-types, GET/POST /links, GET/PATCH/DELETE /links/{id}
    #   → app/controllers/link_controller.py
    app.include_router(link_router, prefix=API_PREFIX)

    # トポロジー: GET /topology, /topology/path, /nodes/{id}/upstream, /nodes/{id}/impact
    #   → app/controllers/topology_controller.py
    app.include_router(topology_router, prefix=API_PREFIX)

    # 観測データ: POST /telemetry/traffic, /telemetry/node-kpis,
    #   GET /links/{id}/traffic, /nodes/{id}/kpis, /telemetry/top-links
    #   → app/controllers/telemetry_controller.py
    app.include_router(telemetry_router, prefix=API_PREFIX)

    # アラーム: GET /alarm-types, GET/POST /alarms, POST /alarms/clear, /alarms/batch, /alarms/ack,
    #   GET /alarms/export.csv, GET /alarms/{id}, POST /alarms/{id}/ack|unack|clear|comments
    #   → app/controllers/alarm_controller.py
    app.include_router(alarm_router, prefix=API_PREFIX)

    # 障害マスク: GET/POST /masks, POST /masks/preview, GET/PATCH /masks/{id}, POST /masks/{id}/cancel
    #   → app/controllers/mask_controller.py
    app.include_router(mask_router, prefix=API_PREFIX)

    # 管理: /admin/users, /admin/api-keys, /admin/audit-logs, GET /thresholds, PUT /thresholds/{metric}
    #   → app/controllers/admin_controller.py
    app.include_router(admin_router, prefix=API_PREFIX)

    # 運用: GET /health/live, /health/ready, /metrics（/api/v1 は付けない。監視ツールが呼ぶ）
    #   → このファイルの下のほう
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
