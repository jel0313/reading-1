"""
認証サービス。

  POST /auth/login    パスワード検証 → access(JWT 15分) + refresh(Cookie 7日)
  POST /auth/refresh  refresh を検証 → 古いものを失効して新しいものを発行（ローテーション）
                      失効済みの refresh が来たら盗難とみなし、そのログインの系列(family)を全部失効
  POST /auth/logout   系列を失効
"""
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import asyncpg

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra.audit import audit


@dataclass
class Session:
    access_token: str
    expires_in: int
    refresh_token: str
    token_id: uuid.UUID


async def issue_session(conn: asyncpg.Connection, user_id: int, role: str, ua: str | None, ip: str | None,
                        family_id: uuid.UUID | None = None) -> Session:
    family_id = family_id or uuid.uuid4()
    raw, token_id = security.generate_token(48), uuid.uuid4()
    await conn.execute(
        """INSERT INTO refresh_tokens (id, user_id, token_hash, family_id, expires_at, user_agent, ip_address)
           VALUES ($1, $2, $3, $4, $5, $6, $7)""",
        token_id, user_id, security.hash_token(raw), family_id,
        datetime.now(timezone.utc) + timedelta(days=get_settings().refresh_token_expire_days), (ua or "")[:255], ip,
    )
    access, expires_in = security.create_access_token(user_id, role, str(family_id))
    return Session(access, expires_in, raw, token_id)


async def login(conn: asyncpg.Connection, email: str, password: str, ua: str | None, ip: str | None) -> Session:
    s = get_settings()
    user = await conn.fetchrow(
        "SELECT id, role, is_active, password_hash, locked_until FROM users WHERE email = $1", email)
    if user is None:
        security.dummy_verify(password)  # 存在しないメールでも同じ時間をかける（ユーザー列挙対策）
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS)
    now = datetime.now(timezone.utc)
    if user["locked_until"] and user["locked_until"] > now:
        raise AppError(ErrorCode.AUTH_ACCOUNT_LOCKED,
                       headers={"Retry-After": str(int((user["locked_until"] - now).total_seconds()) + 1)})
    if not security.verify_password(password, user["password_hash"]):
        # 失敗回数の加算とロックを 1 文の UPDATE で（同時に失敗してもカウントがずれない）
        await conn.execute(
            """UPDATE users SET failed_login_count = failed_login_count + 1,
                   locked_until = CASE WHEN failed_login_count + 1 >= $2 THEN now() + make_interval(mins => $3) ELSE locked_until END
               WHERE id = $1""",
            user["id"], s.login_max_failed_attempts, s.login_lock_minutes)
        await audit(conn, "auth.login_failed", actor_id=user["id"], ip=ip)
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS)
    if not user["is_active"]:
        raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)
    async with conn.transaction():
        await conn.execute("UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = $1", user["id"])
        session = await issue_session(conn, user["id"], user["role"], ua, ip)
        await audit(conn, "auth.login", actor_id=user["id"], ip=ip)
    return session


async def refresh(conn: asyncpg.Connection, raw: str, ua: str | None, ip: str | None) -> Session:
    reused = False
    async with conn.transaction():
        # FOR UPDATE: 同じトークンで同時に 2 回来ても、2 本目は 1 本目の完了を待つ（二重発行を防ぐ）
        row = await conn.fetchrow(
            "SELECT id, user_id, family_id, expires_at, revoked_at FROM refresh_tokens WHERE token_hash = $1 FOR UPDATE",
            security.hash_token(raw))
        if row is None:
            raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
        if row["revoked_at"] is not None:
            await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE family_id = $1 AND revoked_at IS NULL",
                               row["family_id"])
            await audit(conn, "auth.refresh_reuse_detected", actor_id=row["user_id"], ip=ip)
            reused = True  # ここで raise するとロールバックされて失効処理が消えるので、確定後に raise する
        elif row["expires_at"] <= datetime.now(timezone.utc):
            raise AppError(ErrorCode.AUTH_TOKEN_EXPIRED)
        else:
            user = await conn.fetchrow("SELECT id, role, is_active FROM users WHERE id = $1", row["user_id"])
            if not user["is_active"]:
                raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)
            session = await issue_session(conn, user["id"], user["role"], ua, ip, family_id=row["family_id"])
            await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE id = $1", row["id"])
    if reused:
        raise AppError(ErrorCode.AUTH_REFRESH_TOKEN_REUSED)
    return session


async def logout(conn: asyncpg.Connection, raw: str | None) -> None:
    if raw:
        await conn.execute(
            """UPDATE refresh_tokens SET revoked_at = now()
               WHERE family_id = (SELECT family_id FROM refresh_tokens WHERE token_hash = $1) AND revoked_at IS NULL""",
            security.hash_token(raw))


async def change_password(conn: asyncpg.Connection, user_id: int, current: str, new: str, ip: str | None) -> None:
    row = await conn.fetchrow("SELECT email, password_hash FROM users WHERE id = $1", user_id)
    if not security.verify_password(current, row["password_hash"]):
        raise AppError(ErrorCode.AUTH_WRONG_CURRENT_PASSWORD)
    security.validate_password_policy(new, row["email"])
    async with conn.transaction():
        await conn.execute("UPDATE users SET password_hash = $2 WHERE id = $1", user_id, security.hash_password(new))
        await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = $1 AND revoked_at IS NULL", user_id)
        await audit(conn, "auth.password_changed", actor_id=user_id, ip=ip)
