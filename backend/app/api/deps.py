"""
依存関数（FastAPI の Depends）。認証・認可の入口はすべてここ。

【認証の 2 方式】
  ブラウザ（人）      : Authorization: Bearer <JWT>         → kind="user"
  外部システム（機械）: X-API-Key: sk_xxxx_yyyy            → kind="api_key"（特定ショップ専用・scope 制限あり）

【認可の 3 段階】
  1. ログインしているか            → get_actor / CurrentUser
  2. プラットフォームの役割         → require_admin（admin / support）
  3. ショップ内の権限（テナント）   → shop_perm(Perm.PRODUCT_WRITE)
"""
import hmac
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated

import asyncpg
from fastapi import Depends, Header, Path, Request
from fastapi.security import OAuth2PasswordBearer
from starlette.requests import HTTPConnection

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import Perm, permissions_for_shop_role
from app.infra import flags, rate_limit
from app.infra.db import get_conn

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)
Conn = Annotated[asyncpg.Connection, Depends(get_conn)]


def client_ip(request: Request) -> str | None:
    # Nginx の裏では uvicorn --proxy-headers --forwarded-allow-ips=<nginx> で X-Forwarded-For を反映させる
    return request.client.host if request.client else None


@dataclass(frozen=True)
class Actor:
    kind: str  # "user" | "api_key"
    user_id: int | None = None
    email: str | None = None
    display_name: str | None = None
    role: str = "customer"  # プラットフォームの役割
    api_key_id: int | None = None
    api_key_shop_id: int | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)
    ip: str | None = None
    session_id: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.kind == "user" and self.role == "admin"

    @property
    def is_staff(self) -> bool:  # 管理画面を見られる人（admin + support）
        return self.kind == "user" and self.role in ("admin", "support")

    @property
    def id_for_audit(self) -> int | None:
        return self.user_id if self.kind == "user" else self.api_key_id


async def _actor_from_api_key(conn: asyncpg.Connection, raw: str, ip: str | None) -> Actor:
    # 形式: sk_<prefix(8)>_<secret>
    parts = raw.split("_")
    if len(parts) != 3 or parts[0] != "sk":
        raise AppError(ErrorCode.AUTH_API_KEY_INVALID)
    row = await conn.fetchrow(
        "SELECT k.id, k.shop_id, k.key_hash, k.scopes, k.expires_at, k.revoked_at, s.status AS shop_status "
        "FROM api_keys k JOIN shops s ON s.id = k.shop_id WHERE k.prefix = $1",
        parts[1],
    )
    if row is None or not hmac.compare_digest(row["key_hash"], security.hash_token(raw)):
        raise AppError(ErrorCode.AUTH_API_KEY_INVALID)
    if row["revoked_at"] or (row["expires_at"] and row["expires_at"] < datetime.now(timezone.utc)):
        raise AppError(ErrorCode.AUTH_API_KEY_INVALID)
    if row["shop_status"] == "suspended":
        raise AppError(ErrorCode.SHOP_NOT_ACTIVE)
    await conn.execute("UPDATE api_keys SET last_used_at = now() WHERE id = $1", row["id"])
    return Actor(kind="api_key", api_key_id=row["id"], api_key_shop_id=row["shop_id"],
                 scopes=frozenset(row["scopes"]), ip=ip)


async def get_optional_actor(
    request: Request,
    conn: Conn,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> Actor | None:
    ip = client_ip(request)
    if x_api_key:
        return await _actor_from_api_key(conn, x_api_key, ip)
    if not token:
        return None
    payload = security.decode_access_token(token)
    # JWT の role は信じず DB で最新状態を確認（停止されたユーザーを即座に締め出すため）
    user = await conn.fetchrow("SELECT id, email, display_name, role, status FROM users WHERE id = $1", int(payload["sub"]))
    if user is None:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    if user["status"] != "active":
        raise AppError(ErrorCode.AUTH_ACCOUNT_SUSPENDED)
    return Actor(kind="user", user_id=user["id"], email=user["email"], display_name=user["display_name"],
                 role=user["role"], ip=ip, session_id=payload.get("sid"))


async def get_actor(actor: Annotated[Actor | None, Depends(get_optional_actor)]) -> Actor:
    if actor is None:
        raise AppError(ErrorCode.AUTH_NOT_AUTHENTICATED, headers={"WWW-Authenticate": "Bearer"})
    return actor


async def get_user(actor: Annotated[Actor, Depends(get_actor)]) -> Actor:
    """人間のユーザーだけが使える API（カート・注文など）。API キーでは呼べない。"""
    if actor.kind != "user":
        raise AppError(ErrorCode.PERMISSION_DENIED, "この API は API キーでは利用できません。")
    return actor


OptionalActor = Annotated[Actor | None, Depends(get_optional_actor)]
AnyActor = Annotated[Actor, Depends(get_actor)]
CurrentUser = Annotated[Actor, Depends(get_user)]


async def require_staff(actor: CurrentUser) -> Actor:
    if not actor.is_staff:
        raise AppError(ErrorCode.ADMIN_REQUIRED)
    return actor


async def require_admin(actor: CurrentUser) -> Actor:
    if not actor.is_admin:
        raise AppError(ErrorCode.ADMIN_REQUIRED)
    return actor


StaffUser = Annotated[Actor, Depends(require_staff)]
AdminUser = Annotated[Actor, Depends(require_admin)]


# ---------------------------------------------------------------- ショップ（テナント）権限
@dataclass(frozen=True)
class ShopContext:
    shop_id: int
    role: str | None
    perms: frozenset[Perm]
    actor: Actor


async def resolve_shop_access(conn: asyncpg.Connection, actor: Actor, shop_id: int, perm: Perm) -> ShopContext:
    if actor.kind == "api_key":
        if actor.api_key_shop_id != shop_id:
            raise AppError(ErrorCode.SHOP_NOT_FOUND)  # 他ショップのキーでは存在すら教えない
        if perm.value not in actor.scopes:
            raise AppError(ErrorCode.API_KEY_SCOPE_DENIED, details=[{"required_scope": perm.value}])
        return ShopContext(shop_id, None, frozenset(Perm(s) for s in actor.scopes), actor)

    role = await conn.fetchval("SELECT role FROM shop_members WHERE shop_id = $1 AND user_id = $2", shop_id, actor.user_id)
    if actor.is_admin:
        perms = frozenset(Perm)  # プラットフォーム管理者は全ショップを操作できる（監査ログに残る）
    elif role is None:
        raise AppError(ErrorCode.SHOP_NOT_FOUND)
    else:
        perms = frozenset(permissions_for_shop_role(role))
    if perm not in perms:
        raise AppError(ErrorCode.SHOP_PERMISSION_DENIED, details=[{"required_permission": perm.value, "your_role": role}])
    return ShopContext(shop_id, role, perms, actor)


def shop_perm(perm: Perm) -> Callable:
    """使い方: ctx: Annotated[ShopContext, Depends(shop_perm(Perm.PRODUCT_WRITE))]"""

    async def dep(conn: Conn, actor: AnyActor, shop_id: Annotated[int, Path(ge=1)]) -> ShopContext:
        return await resolve_shop_access(conn, actor, shop_id, perm)

    return dep


# ---------------------------------------------------------------- その他
def limit_by_ip(name: str, limit: int, window_seconds: int) -> Callable:
    async def dep(request: Request) -> None:
        if get_settings().rate_limit_enabled:
            await rate_limit.hit(f"{name}:{client_ip(request)}", limit, window_seconds)

    return dep


def limit_by_user(name: str, limit: int, window_seconds: int) -> Callable:
    async def dep(actor: AnyActor) -> None:
        if get_settings().rate_limit_enabled:
            await rate_limit.hit(f"{name}:{actor.kind}:{actor.id_for_audit}", limit, window_seconds)

    return dep


async def require_csrf_header(request: Request) -> None:
    """Cookie を使う API は独自ヘッダー必須（別オリジンの罠サイトからは CORS で送れない）。"""
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        raise AppError(ErrorCode.CSRF_HEADER_MISSING)


async def maintenance_guard(request: HTTPConnection) -> None:
    """メンテナンスモード中は書き込み系を止める（認証・管理 API は除く）。WebSocket にも適用されるので HTTPConnection で受ける。"""
    if request.scope["type"] != "http" or request.scope["method"] in ("GET", "HEAD", "OPTIONS"):
        return
    path = request.url.path
    if path.startswith(("/api/v1/auth", "/api/v1/admin", "/api/v1/payments/webhooks")):
        return
    if await flags.is_enabled("maintenance_mode"):
        raise AppError(ErrorCode.MAINTENANCE_MODE, headers={"Retry-After": "300"})


IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]
