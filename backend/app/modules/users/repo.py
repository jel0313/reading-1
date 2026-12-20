"""users / addresses / one_time_tokens / refresh_tokens の SQL。"""
import uuid
from datetime import datetime
from typing import Any

import asyncpg

from app.api.sql import build_update_set

PUBLIC = "id, email, display_name, role, status, email_verified_at, totp_enabled_at IS NOT NULL AS mfa_enabled, created_at"


async def get(conn: asyncpg.Connection, user_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow(f"SELECT {PUBLIC} FROM users WHERE id = $1", user_id)


async def get_auth(conn: asyncpg.Connection, *, email: str | None = None, user_id: int | None = None) -> asyncpg.Record | None:
    cond, val = ("email = $1", email) if email is not None else ("id = $1", user_id)
    return await conn.fetchrow(
        f"SELECT {PUBLIC}, password_hash, totp_secret_enc, failed_login_count, locked_until FROM users WHERE {cond}", val
    )


async def get_by_email(conn: asyncpg.Connection, email: str) -> asyncpg.Record | None:
    return await conn.fetchrow(f"SELECT {PUBLIC} FROM users WHERE email = $1", email)  # citext なので大小無視


async def create(conn: asyncpg.Connection, *, email: str, password_hash: str | None, display_name: str,
                 email_verified: bool = False) -> asyncpg.Record:
    return await conn.fetchrow(
        f"""
        INSERT INTO users (email, password_hash, display_name, email_verified_at)
        VALUES ($1, $2, $3, CASE WHEN $4 THEN now() END)
        RETURNING {PUBLIC}
        """,
        email, password_hash, display_name, email_verified,
    )


async def update(conn: asyncpg.Connection, user_id: int, fields: dict[str, Any]) -> asyncpg.Record | None:
    if not fields:
        return await get(conn, user_id)
    set_sql, values = build_update_set(fields, {"display_name", "role", "status"}, start=2)
    return await conn.fetchrow(f"UPDATE users SET {set_sql} WHERE id = $1 RETURNING {PUBLIC}", user_id, *values)


async def set_password(conn: asyncpg.Connection, user_id: int, password_hash: str) -> None:
    await conn.execute(
        "UPDATE users SET password_hash = $2, failed_login_count = 0, locked_until = NULL WHERE id = $1",
        user_id, password_hash,
    )


async def mark_email_verified(conn: asyncpg.Connection, user_id: int) -> None:
    await conn.execute("UPDATE users SET email_verified_at = COALESCE(email_verified_at, now()) WHERE id = $1", user_id)


async def register_failed_login(conn: asyncpg.Connection, user_id: int, max_attempts: int, lock_minutes: int) -> None:
    # 読んで→計算して→書く、ではなく 1 文で完結させる（同時ログイン失敗でもカウントがずれない）
    await conn.execute(
        """
        UPDATE users SET failed_login_count = failed_login_count + 1,
            locked_until = CASE WHEN failed_login_count + 1 >= $2 THEN now() + make_interval(mins => $3) ELSE locked_until END
        WHERE id = $1
        """,
        user_id, max_attempts, lock_minutes,
    )


async def reset_failed_login(conn: asyncpg.Connection, user_id: int) -> None:
    await conn.execute("UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = $1", user_id)


async def set_totp(conn: asyncpg.Connection, user_id: int, secret_enc: str | None) -> None:
    await conn.execute(
        "UPDATE users SET totp_secret_enc = $2, totp_enabled_at = CASE WHEN $2::text IS NULL THEN NULL ELSE now() END WHERE id = $1",
        user_id, secret_enc,
    )


# ---------------------------------------------------------------- one-time tokens
async def create_one_time_token(conn: asyncpg.Connection, user_id: int, purpose: str, token_hash: str, expires_at: datetime) -> None:
    # 同じ目的の古いトークンは無効化（最後に送ったリンクだけ有効）
    await conn.execute(
        "UPDATE one_time_tokens SET used_at = now() WHERE user_id = $1 AND purpose = $2 AND used_at IS NULL", user_id, purpose
    )
    await conn.execute(
        "INSERT INTO one_time_tokens (user_id, purpose, token_hash, expires_at) VALUES ($1, $2, $3, $4)",
        user_id, purpose, token_hash, expires_at,
    )


async def consume_one_time_token(conn: asyncpg.Connection, purpose: str, token_hash: str) -> int | None:
    """有効なら使用済みにして user_id を返す。UPDATE ... RETURNING で「確認と消費」を 1 文で行う（二重使用防止）。"""
    return await conn.fetchval(
        """
        UPDATE one_time_tokens SET used_at = now()
        WHERE token_hash = $1 AND purpose = $2 AND used_at IS NULL AND expires_at > now()
        RETURNING user_id
        """,
        token_hash, purpose,
    )


# ---------------------------------------------------------------- recovery codes
async def replace_recovery_codes(conn: asyncpg.Connection, user_id: int, hashes: list[str]) -> None:
    await conn.execute("DELETE FROM recovery_codes WHERE user_id = $1", user_id)
    await conn.executemany("INSERT INTO recovery_codes (user_id, code_hash) VALUES ($1, $2)", [(user_id, h) for h in hashes])


async def consume_recovery_code(conn: asyncpg.Connection, user_id: int, code_hash: str) -> bool:
    return await conn.fetchval(
        "UPDATE recovery_codes SET used_at = now() WHERE user_id = $1 AND code_hash = $2 AND used_at IS NULL RETURNING id",
        user_id, code_hash,
    ) is not None


# ---------------------------------------------------------------- refresh tokens (sessions)
async def create_refresh_token(conn: asyncpg.Connection, *, token_id: uuid.UUID, user_id: int, token_hash: str,
                               family_id: uuid.UUID, expires_at: datetime, user_agent: str | None, ip: str | None) -> None:
    await conn.execute(
        """
        INSERT INTO refresh_tokens (id, user_id, token_hash, family_id, expires_at, user_agent, ip_address)
        VALUES ($1, $2, $3, $4, $5, $6, $7)
        """,
        token_id, user_id, token_hash, family_id, expires_at, (user_agent or "")[:255], ip,
    )


async def get_refresh_for_update(conn: asyncpg.Connection, token_hash: str) -> asyncpg.Record | None:
    return await conn.fetchrow(
        "SELECT id, user_id, family_id, expires_at, revoked_at FROM refresh_tokens WHERE token_hash = $1 FOR UPDATE",
        token_hash,
    )


async def revoke_refresh(conn: asyncpg.Connection, token_id: uuid.UUID, replaced_by: uuid.UUID | None = None) -> None:
    await conn.execute(
        "UPDATE refresh_tokens SET revoked_at = now(), replaced_by = $2 WHERE id = $1 AND revoked_at IS NULL",
        token_id, replaced_by,
    )


async def revoke_family(conn: asyncpg.Connection, family_id: uuid.UUID, user_id: int | None = None) -> int:
    result = await conn.execute(
        "UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = $1 AND revoked_at IS NULL "
        "AND ($2::bigint IS NULL OR user_id = $2)",
        family_id, user_id,
    )
    return int(result.split()[-1])


async def revoke_all_sessions(conn: asyncpg.Connection, user_id: int) -> None:
    await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = $1 AND revoked_at IS NULL", user_id)


async def list_sessions(conn: asyncpg.Connection, user_id: int) -> list[asyncpg.Record]:
    """
    DISTINCT ON: グループ（family_id）ごとに「最初の 1 行」だけ取る PostgreSQL の便利構文。
    ORDER BY family_id, created_at DESC と組み合わせて「各セッションの最新トークン」を取る。
    """
    return await conn.fetch(
        """
        SELECT * FROM (
            SELECT DISTINCT ON (family_id) family_id AS id, user_agent, ip_address, created_at AS last_used_at, expires_at
            FROM refresh_tokens
            WHERE user_id = $1 AND revoked_at IS NULL AND expires_at > now()
            ORDER BY family_id, created_at DESC
        ) s ORDER BY last_used_at DESC
        """,
        user_id,
    )


# ---------------------------------------------------------------- addresses
ADDRESS_COLS = "id, name, postal_code, prefecture, city, line1, line2, phone, is_default, created_at"


async def list_addresses(conn: asyncpg.Connection, user_id: int) -> list[asyncpg.Record]:
    return await conn.fetch(
        f"SELECT {ADDRESS_COLS} FROM addresses WHERE user_id = $1 ORDER BY is_default DESC, id", user_id
    )


async def get_address(conn: asyncpg.Connection, user_id: int, address_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow(f"SELECT {ADDRESS_COLS} FROM addresses WHERE id = $1 AND user_id = $2", address_id, user_id)


async def create_address(conn: asyncpg.Connection, user_id: int, data: dict[str, Any]) -> asyncpg.Record:
    return await conn.fetchrow(
        f"""
        INSERT INTO addresses (user_id, name, postal_code, prefecture, city, line1, line2, phone, is_default)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING {ADDRESS_COLS}
        """,
        user_id, data["name"], data["postal_code"], data["prefecture"], data["city"], data["line1"],
        data["line2"], data["phone"], data["is_default"],
    )


async def clear_default_address(conn: asyncpg.Connection, user_id: int) -> None:
    await conn.execute("UPDATE addresses SET is_default = FALSE WHERE user_id = $1 AND is_default", user_id)


async def update_address(conn: asyncpg.Connection, user_id: int, address_id: int, fields: dict[str, Any]) -> asyncpg.Record | None:
    allowed = {"name", "postal_code", "prefecture", "city", "line1", "line2", "phone", "is_default"}
    set_sql, values = build_update_set(fields, allowed, start=3)
    if not set_sql:
        return await get_address(conn, user_id, address_id)
    return await conn.fetchrow(
        f"UPDATE addresses SET {set_sql} WHERE id = $1 AND user_id = $2 RETURNING {ADDRESS_COLS}", address_id, user_id, *values
    )


async def delete_address(conn: asyncpg.Connection, user_id: int, address_id: int) -> bool:
    return (await conn.execute("DELETE FROM addresses WHERE id = $1 AND user_id = $2", address_id, user_id)).endswith(" 1")
