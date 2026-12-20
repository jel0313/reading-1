"""ショップ（テナント）・メンバー・API キー。"""
import secrets
from datetime import datetime, timedelta, timezone

import asyncpg

from app.api.deps import Actor, ShopContext
from app.api.sql import build_update_set
from app.core import security
from app.core.errors import AppError, ErrorCode
from app.core.permissions import permissions_for_shop_role
from app.infra.audit import audit
from app.modules.shops.schemas import ApiKeyCreate, ShopCreate, ShopUpdate

SHOP_COLS = "s.id, s.slug, s.name, s.description, s.status, s.owner_id, s.created_at"


def _with_role(row: asyncpg.Record) -> dict:
    d = dict(row)
    if "my_role" in d:
        d["my_permissions"] = sorted(p.value for p in permissions_for_shop_role(d["my_role"]))
    return d


async def create_shop(conn: asyncpg.Connection, user: Actor, data: ShopCreate) -> dict:
    verified = await conn.fetchval("SELECT email_verified_at IS NOT NULL FROM users WHERE id = $1", user.user_id)
    if not verified:
        raise AppError(ErrorCode.AUTH_EMAIL_NOT_VERIFIED)
    try:
        async with conn.transaction():
            shop_id = await conn.fetchval(
                "INSERT INTO shops (slug, name, description, owner_id) VALUES ($1, $2, $3, $4) RETURNING id",
                data.slug, data.name, data.description, user.user_id,
            )
            await conn.execute("INSERT INTO shop_members (shop_id, user_id, role) VALUES ($1, $2, 'owner')", shop_id, user.user_id)
            await audit(conn, "shop.created", actor_id=user.user_id, shop_id=shop_id, ip=user.ip)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.SHOP_SLUG_ALREADY_EXISTS)
    return await get_my_shop(conn, user, shop_id)


async def list_my_shops(conn: asyncpg.Connection, user: Actor) -> list[dict]:
    rows = await conn.fetch(
        f"SELECT {SHOP_COLS}, m.role AS my_role FROM shops s JOIN shop_members m ON m.shop_id = s.id AND m.user_id = $1 ORDER BY s.id",
        user.user_id,
    )
    return [_with_role(r) for r in rows]


async def get_my_shop(conn: asyncpg.Connection, user: Actor, shop_id: int) -> dict:
    row = await conn.fetchrow(
        f"SELECT {SHOP_COLS}, m.role AS my_role FROM shops s LEFT JOIN shop_members m ON m.shop_id = s.id AND m.user_id = $2 WHERE s.id = $1",
        shop_id, user.user_id,
    )
    if row is None:
        raise AppError(ErrorCode.SHOP_NOT_FOUND)
    return _with_role(row)


async def get_public_shop(conn: asyncpg.Connection, slug: str) -> dict:
    row = await conn.fetchrow(f"SELECT {SHOP_COLS} FROM shops s WHERE s.slug = $1 AND s.status = 'active'", slug)
    if row is None:
        raise AppError(ErrorCode.SHOP_NOT_FOUND)
    return dict(row)


async def update_shop(conn: asyncpg.Connection, ctx: ShopContext, data: ShopUpdate) -> None:
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    if fields:
        set_sql, values = build_update_set(fields, {"name", "description"}, start=2)
        await conn.execute(f"UPDATE shops SET {set_sql} WHERE id = $1", ctx.shop_id, *values)


# ---------------------------------------------------------------- メンバー
MEMBER_SQL = """
    SELECT u.id AS user_id, u.email, u.display_name, m.role, m.created_at
    FROM shop_members m JOIN users u ON u.id = m.user_id WHERE m.shop_id = $1
"""


async def list_members(conn: asyncpg.Connection, shop_id: int) -> list[dict]:
    rows = await conn.fetch(MEMBER_SQL + " ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'manager' THEN 1 ELSE 2 END, m.created_at", shop_id)
    return [dict(r) for r in rows]


async def add_member(conn: asyncpg.Connection, ctx: ShopContext, email: str, role: str) -> None:
    uid = await conn.fetchval("SELECT id FROM users WHERE email = $1 AND status = 'active'", email)
    if uid is None:
        raise AppError(ErrorCode.USER_NOT_FOUND)
    try:
        await conn.execute("INSERT INTO shop_members (shop_id, user_id, role) VALUES ($1, $2, $3)", ctx.shop_id, uid, role)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.SHOP_MEMBER_ALREADY_EXISTS)
    await audit(conn, "shop.member_added", actor_id=ctx.actor.id_for_audit, shop_id=ctx.shop_id, target_type="user",
                target_id=uid, detail={"role": role})


async def _ensure_not_owner(conn: asyncpg.Connection, shop_id: int, user_id: int) -> None:
    role = await conn.fetchval("SELECT role FROM shop_members WHERE shop_id = $1 AND user_id = $2", shop_id, user_id)
    if role is None:
        raise AppError(ErrorCode.USER_NOT_FOUND)
    if role == "owner":
        raise AppError(ErrorCode.SHOP_OWNER_IMMUTABLE)


async def update_member(conn: asyncpg.Connection, ctx: ShopContext, user_id: int, role: str) -> None:
    await _ensure_not_owner(conn, ctx.shop_id, user_id)
    await conn.execute("UPDATE shop_members SET role = $3 WHERE shop_id = $1 AND user_id = $2", ctx.shop_id, user_id, role)
    await audit(conn, "shop.member_role_changed", actor_id=ctx.actor.id_for_audit, shop_id=ctx.shop_id,
                target_type="user", target_id=user_id, detail={"role": role})


async def remove_member(conn: asyncpg.Connection, ctx: ShopContext, user_id: int) -> None:
    await _ensure_not_owner(conn, ctx.shop_id, user_id)
    await conn.execute("DELETE FROM shop_members WHERE shop_id = $1 AND user_id = $2", ctx.shop_id, user_id)
    await audit(conn, "shop.member_removed", actor_id=ctx.actor.id_for_audit, shop_id=ctx.shop_id,
                target_type="user", target_id=user_id)


# ---------------------------------------------------------------- API キー
API_KEY_COLS = "id, name, prefix, scopes, last_used_at, expires_at, revoked_at, created_at"


async def create_api_key(conn: asyncpg.Connection, ctx: ShopContext, data: ApiKeyCreate) -> dict:
    prefix = secrets.token_hex(4)                       # 検索用（DB に平文で保存してよい部分）
    raw = f"sk_{prefix}_{secrets.token_urlsafe(32)}"    # 全体はハッシュでのみ保存
    expires = datetime.now(timezone.utc) + timedelta(days=data.expires_in_days) if data.expires_in_days else None
    row = await conn.fetchrow(
        f"""INSERT INTO api_keys (shop_id, name, prefix, key_hash, scopes, created_by, expires_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING {API_KEY_COLS}""",
        ctx.shop_id, data.name, prefix, security.hash_token(raw), [s.value for s in data.scopes],
        ctx.actor.user_id, expires,
    )
    await audit(conn, "shop.api_key_created", actor_id=ctx.actor.id_for_audit, shop_id=ctx.shop_id,
                target_type="api_key", target_id=row["id"], detail={"scopes": row["scopes"]})
    return {**dict(row), "key": raw}


async def list_api_keys(conn: asyncpg.Connection, shop_id: int) -> list[dict]:
    return [dict(r) for r in await conn.fetch(f"SELECT {API_KEY_COLS} FROM api_keys WHERE shop_id = $1 ORDER BY id DESC", shop_id)]


async def revoke_api_key(conn: asyncpg.Connection, ctx: ShopContext, key_id: int) -> None:
    result = await conn.execute(
        "UPDATE api_keys SET revoked_at = now() WHERE id = $1 AND shop_id = $2 AND revoked_at IS NULL", key_id, ctx.shop_id
    )
    if not result.endswith(" 1"):
        raise AppError(ErrorCode.API_KEY_NOT_FOUND)
    await audit(conn, "shop.api_key_revoked", actor_id=ctx.actor.id_for_audit, shop_id=ctx.shop_id,
                target_type="api_key", target_id=key_id)
