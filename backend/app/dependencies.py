"""
依存関数（FastAPI の Depends）。コントローラーの引数に書くと、関数が呼ばれる前に FastAPI が実行してくれる。

  Conn      : DB 接続をプールから 1 本借りる（終わったら自動で返す）
  get_actor : このリクエストは誰からか（実際の確認は app/services/auth_service.py）
  require() : 必要な権限を持っているか

  リクエスト ─→ get_actor ─┬─ Authorization: Bearer <JWT>  → 人（コンソールの利用者）
                           └─ X-API-Key: nk_xxx_yyy         → 機械（収集装置・EMS）
               ─→ require(Perm.X) → 権限がなければ 403

使い方（コントローラー側）:
    @router.post("/nodes")
    async def create(..., actor: Annotated[Actor, Depends(require(Perm.FACILITY_WRITE))]):
"""
from collections.abc import Callable
from typing import Annotated

import asyncpg
from fastapi import Depends, Header, Request
from fastapi.security import OAuth2PasswordBearer

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import Perm
from app.db.pool import get_conn
from app.infra import rate_limit
from app.models.actor import Actor
from app.services import auth_service

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)
Conn = Annotated[asyncpg.Connection, Depends(get_conn)]


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


async def get_actor(
    request: Request,
    conn: Conn,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> Actor:
    ip = client_ip(request)
    if x_api_key:
        return await auth_service.authenticate_api_key(conn, x_api_key, ip)
    if not token:
        raise AppError(ErrorCode.AUTH_NOT_AUTHENTICATED, headers={"WWW-Authenticate": "Bearer"})
    return await auth_service.authenticate_access_token(conn, token, ip)


AnyActor = Annotated[Actor, Depends(get_actor)]


def require(perm: Perm) -> Callable:
    """権限チェックの依存関数を作る（依存関数ファクトリ）。"""

    async def dep(actor: AnyActor) -> Actor:
        if not actor.can(perm):
            raise AppError(ErrorCode.PERMISSION_DENIED, details=[{"required_permission": perm.value,
                                                                  "your_role": actor.role or "api_key"}])
        return actor

    return dep


async def require_user(actor: AnyActor) -> Actor:
    """人だけが使える API（パスワード変更など）。"""
    if actor.kind != "user":
        raise AppError(ErrorCode.PERMISSION_DENIED, "この API は API キーでは利用できません。")
    return actor


Reader = Annotated[Actor, Depends(require(Perm.READ))]
Operator = Annotated[Actor, Depends(require(Perm.ALARM_OPERATE))]
MaskWriter = Annotated[Actor, Depends(require(Perm.MASK_WRITE))]
Engineer = Annotated[Actor, Depends(require(Perm.FACILITY_WRITE))]
Admin = Annotated[Actor, Depends(require(Perm.USER_MANAGE))]
ThresholdWriter = Annotated[Actor, Depends(require(Perm.THRESHOLD_WRITE))]
TelemetryIngest = Annotated[Actor, Depends(require(Perm.TELEMETRY_INGEST))]
AlarmIngest = Annotated[Actor, Depends(require(Perm.ALARM_INGEST))]


async def require_alarm_writer(actor: AnyActor) -> Actor:
    """アラームの発報・復旧通知は、EMS（API キー: alarm:ingest）とオペレーター（alarm:operate）の両方ができる。"""
    if not (actor.can(Perm.ALARM_INGEST) or actor.can(Perm.ALARM_OPERATE)):
        raise AppError(ErrorCode.PERMISSION_DENIED, details=[{"required_permission": "alarm:ingest or alarm:operate"}])
    return actor


AlarmWriter = Annotated[Actor, Depends(require_alarm_writer)]
CurrentUser = Annotated[Actor, Depends(require_user)]


def limit_by_ip(name: str, limit: int, window_seconds: int) -> Callable:
    async def dep(request: Request) -> None:
        if get_settings().rate_limit_enabled:
            rate_limit.hit(f"{name}:{client_ip(request)}", limit, window_seconds)

    return dep


def limit_by_actor(name: str, limit: int, window_seconds: int) -> Callable:
    async def dep(actor: AnyActor) -> None:
        if get_settings().rate_limit_enabled:
            rate_limit.hit(f"{name}:{actor.kind}:{actor.id}", limit, window_seconds)

    return dep


async def require_csrf_header(request: Request) -> None:
    """Cookie を使う API（/auth/refresh 等）は独自ヘッダー必須。罠サイトのフォームからは送れない。"""
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        raise AppError(ErrorCode.CSRF_HEADER_MISSING)
