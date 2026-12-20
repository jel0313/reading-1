"""利用者の SQL。"""
import asyncpg

from app.models.user import User, UserCredential

USER_COLUMNS = "id, email, display_name, role, is_active, created_at"


async def find_by_id(conn: asyncpg.Connection, user_id: int) -> User | None:
    return User.from_optional(await conn.fetchrow(f"SELECT {USER_COLUMNS} FROM users WHERE id = $1", user_id))


async def find_credential_by_email(conn: asyncpg.Connection, email: str) -> UserCredential | None:
    return UserCredential.from_optional(await conn.fetchrow(
        "SELECT id, email, role, is_active, password_hash, locked_until FROM users WHERE email = $1", email))


async def find_credential_by_id(conn: asyncpg.Connection, user_id: int) -> UserCredential | None:
    return UserCredential.from_optional(await conn.fetchrow(
        "SELECT id, email, role, is_active, password_hash, locked_until FROM users WHERE id = $1", user_id))


async def list_all(conn: asyncpg.Connection) -> list[User]:
    return User.from_records(await conn.fetch(f"SELECT {USER_COLUMNS} FROM users ORDER BY id"))


async def insert(conn: asyncpg.Connection, *, email: str, password_hash: str, display_name: str, role: str) -> User:
    return User.from_record(await conn.fetchrow(
        f"""INSERT INTO users (email, password_hash, display_name, role) VALUES ($1, $2, $3, $4)
            RETURNING {USER_COLUMNS}""",
        email, password_hash, display_name, role))


async def update(conn: asyncpg.Connection, user_id: int, *, display_name: str | None, role: str | None,
                 is_active: bool | None) -> User | None:
    """None の項目は変更しない（COALESCE で今の値のまま）。"""
    return User.from_optional(await conn.fetchrow(
        f"""UPDATE users SET display_name = COALESCE($2, display_name), role = COALESCE($3, role),
                             is_active = COALESCE($4, is_active)
            WHERE id = $1 RETURNING {USER_COLUMNS}""",
        user_id, display_name, role, is_active))


async def record_failed_login(conn: asyncpg.Connection, user_id: int, max_attempts: int, lock_minutes: int) -> None:
    """失敗回数の加算とロックを 1 文の UPDATE で（同時に失敗してもカウントがずれない）。"""
    await conn.execute(
        """UPDATE users SET failed_login_count = failed_login_count + 1,
               locked_until = CASE WHEN failed_login_count + 1 >= $2 THEN now() + make_interval(mins => $3) ELSE locked_until END
           WHERE id = $1""",
        user_id, max_attempts, lock_minutes)


async def reset_failed_login(conn: asyncpg.Connection, user_id: int) -> None:
    await conn.execute("UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = $1", user_id)


async def update_password(conn: asyncpg.Connection, user_id: int, password_hash: str) -> None:
    await conn.execute("UPDATE users SET password_hash = $2 WHERE id = $1", user_id, password_hash)
