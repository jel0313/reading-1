"""
依存関数（FastAPI の Depends）。「このリクエストは誰からで、何をしてよいか」をここで決める。

  リクエスト ─→ get_actor ─┬─ Authorization: Bearer <JWT>  → 人（コンソールの利用者）
                           └─ X-API-Key: nk_xxx_yyy         → 機械（収集装置・EMS）
               ─→ require(Perm.X) → 権限がなければ 403

使い方（ルーター側）:
    @router.post("/nodes")
    async def create(..., actor: Annotated[Actor, Depends(require(Perm.FACILITY_WRITE))]):
"""
import hmac
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated

import asyncpg
from fastapi import Depends, Header, Request
from fastapi.security import OAuth2PasswordBearer

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import ROLE_PERMISSIONS, Perm
from app.db.pool import get_conn
from app.infra import rate_limit

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)
Conn = Annotated[asyncpg.Connection, Depends(get_conn)]


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


@dataclass(frozen=True)
class Actor:
    kind: str                       # "user" | "api_key"
    id: int
    name: str
    role: str | None                # 人のときだけ
    perms: frozenset[Perm] = field(default_factory=frozenset)
    ip: str | None = None
    session_id: str | None = None

    def can(self, perm: Perm) -> bool:
        return perm in self.perms


async def _from_api_key(conn: asyncpg.Connection, raw: str, ip: str | None) -> Actor:
    parts = raw.split("_", 2)  # 形式: nk_<prefix>_<secret>（secret 自体に "_" が含まれうるので最大 2 回だけ分割）
    if len(parts) != 3 or parts[0] != "nk":
        raise AppError(ErrorCode.AUTH_API_KEY_INVALID)
    row = await conn.fetchrow("SELECT id, name, key_hash, scopes, revoked_at FROM api_keys WHERE prefix = $1", parts[1])
    # compare_digest: 一致する文字数で処理時間が変わらない比較（タイミング攻撃対策）
    if row is None or row["revoked_at"] or not hmac.compare_digest(row["key_hash"], security.hash_token(raw)):
        raise AppError(ErrorCode.AUTH_API_KEY_INVALID)
    await conn.execute("UPDATE api_keys SET last_used_at = now() WHERE id = $1", row["id"])
    return Actor("api_key", row["id"], row["name"], None, frozenset(Perm(s) for s in row["scopes"]), ip)


async def get_actor(
    request: Request,
    conn: Conn,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> Actor:
    ip = client_ip(request)
    if x_api_key:
        return await _from_api_key(conn, x_api_key, ip)
    if not token:
        raise AppError(ErrorCode.AUTH_NOT_AUTHENTICATED, headers={"WWW-Authenticate": "Bearer"})
    payload = security.decode_access_token(token)
    # JWT の中の role は信じず、DB の最新状態で判断する（無効化・権限変更を即時反映するため）
    user = await conn.fetchrow("SELECT id, display_name, role, is_active FROM users WHERE id = $1", int(payload["sub"]))
    if user is None:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    if not user["is_active"]:
        raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)
    return Actor("user", user["id"], user["display_name"], user["role"], frozenset(ROLE_PERMISSIONS[user["role"]]), ip,
                 payload.get("sid"))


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
