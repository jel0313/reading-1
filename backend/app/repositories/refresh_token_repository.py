"""リフレッシュトークンの SQL（DB にはトークンそのものではなくハッシュだけを保存する）。"""
import uuid
from datetime import datetime

import asyncpg

from app.models.user import RefreshToken


async def insert(conn: asyncpg.Connection, *, token_id: uuid.UUID, user_id: int, token_hash: str, family_id: uuid.UUID,
                 expires_at: datetime, user_agent: str, ip: str | None) -> None:
    await conn.execute(
        """INSERT INTO refresh_tokens (id, user_id, token_hash, family_id, expires_at, user_agent, ip_address)
           VALUES ($1, $2, $3, $4, $5, $6, $7)""",
        token_id, user_id, token_hash, family_id, expires_at, user_agent, ip)


async def find_by_hash_for_update(conn: asyncpg.Connection, token_hash: str) -> RefreshToken | None:
    """FOR UPDATE: 同じトークンで同時に 2 回来ても、2 本目は 1 本目の完了を待つ（二重発行を防ぐ）。"""
    return RefreshToken.from_optional(await conn.fetchrow(
        "SELECT id, user_id, family_id, expires_at, revoked_at FROM refresh_tokens WHERE token_hash = $1 FOR UPDATE",
        token_hash))


async def revoke(conn: asyncpg.Connection, token_id: uuid.UUID) -> None:
    await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE id = $1", token_id)


async def revoke_family(conn: asyncpg.Connection, family_id: uuid.UUID) -> None:
    await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = $1 AND revoked_at IS NULL", family_id)


async def revoke_family_of(conn: asyncpg.Connection, token_hash: str) -> None:
    """このトークンと同じ系列（同じログインから続くもの）をすべて無効化する（ログアウト）。"""
    await conn.execute(
        """UPDATE refresh_tokens SET revoked_at = now()
           WHERE family_id = (SELECT family_id FROM refresh_tokens WHERE token_hash = $1) AND revoked_at IS NULL""",
        token_hash)


async def revoke_all_of_user(conn: asyncpg.Connection, user_id: int) -> None:
    await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = $1 AND revoked_at IS NULL", user_id)
