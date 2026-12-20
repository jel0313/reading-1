"""refresh_tokens テーブルへの SQL。"""
import uuid
from datetime import datetime

import asyncpg


async def create(
    conn: asyncpg.Connection,
    *,
    token_id: uuid.UUID,
    user_id: int,
    token_hash: str,
    family_id: uuid.UUID,
    expires_at: datetime,
    user_agent: str | None,
    ip_address: str | None,
) -> None:
    await conn.execute(
        """
        INSERT INTO refresh_tokens (id, user_id, token_hash, family_id, expires_at, user_agent, ip_address)
        VALUES ($1, $2, $3, $4, $5, $6, $7)
        """,
        token_id,
        user_id,
        token_hash,
        family_id,
        expires_at,
        user_agent,
        ip_address,
    )


async def get_by_hash_for_update(conn: asyncpg.Connection, token_hash: str) -> asyncpg.Record | None:
    """
    FOR UPDATE: この行に行ロックをかける（トランザクション内で使う）。
    同じリフレッシュトークンで同時に 2 回 /refresh が来ても、片方は待たされるので
    「2 つとも成功して新しいトークンが 2 本できる」という競合状態を防げる。
    """
    return await conn.fetchrow(
        """
        SELECT id, user_id, family_id, expires_at, revoked_at
        FROM refresh_tokens
        WHERE token_hash = $1
        FOR UPDATE
        """,
        token_hash,
    )


async def revoke(conn: asyncpg.Connection, token_id: uuid.UUID, replaced_by: uuid.UUID | None = None) -> None:
    await conn.execute(
        "UPDATE refresh_tokens SET revoked_at = now(), replaced_by = $2 WHERE id = $1 AND revoked_at IS NULL",
        token_id,
        replaced_by,
    )


async def revoke_family(conn: asyncpg.Connection, family_id: uuid.UUID) -> None:
    await conn.execute(
        "UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = $1 AND revoked_at IS NULL",
        family_id,
    )


async def revoke_all_for_user(conn: asyncpg.Connection, user_id: int) -> None:
    await conn.execute(
        "UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = $1 AND revoked_at IS NULL",
        user_id,
    )
