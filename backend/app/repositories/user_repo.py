"""
users テーブルへの SQL。

【リポジトリ層の役割】
- 「SQL を書く場所」をここに集める。サービス層は SQL を知らずに関数を呼ぶだけ。
- 権限チェックや業務ルールは書かない（それはサービス層の仕事）。
- 引数の conn を外から受け取るので、呼び出し側でトランザクションをまとめられる。
"""
from typing import Any

import asyncpg

from app.repositories._sql import build_update_set

# SELECT * は使わず、列を明示する（password_hash をうっかり返さないためにも有効）
PUBLIC_COLUMNS = "id, email, display_name, role, is_active, created_at"


async def get_by_id(conn: asyncpg.Connection, user_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow(f"SELECT {PUBLIC_COLUMNS} FROM users WHERE id = $1", user_id)


async def get_auth_by_email(conn: asyncpg.Connection, email: str) -> asyncpg.Record | None:
    """ログイン用。パスワードハッシュやロック情報も取る。"""
    return await conn.fetchrow(
        f"""
        SELECT {PUBLIC_COLUMNS}, password_hash, failed_login_count, locked_until
        FROM users
        WHERE lower(email) = lower($1)
        """,
        email,
    )


async def get_password_hash(conn: asyncpg.Connection, user_id: int) -> str | None:
    return await conn.fetchval("SELECT password_hash FROM users WHERE id = $1", user_id)


async def get_by_email(conn: asyncpg.Connection, email: str) -> asyncpg.Record | None:
    return await conn.fetchrow(
        f"SELECT {PUBLIC_COLUMNS} FROM users WHERE lower(email) = lower($1)", email
    )


async def create(
    conn: asyncpg.Connection, *, email: str, password_hash: str, display_name: str, role: str = "user"
) -> asyncpg.Record:
    # RETURNING で INSERT した行をそのまま受け取れる（PostgreSQL の便利機能）
    return await conn.fetchrow(
        f"""
        INSERT INTO users (email, password_hash, display_name, role)
        VALUES ($1, $2, $3, $4)
        RETURNING {PUBLIC_COLUMNS}
        """,
        email,
        password_hash,
        display_name,
        role,
    )


async def list_users(
    conn: asyncpg.Connection, *, q: str | None, limit: int, offset: int
) -> tuple[list[asyncpg.Record], int]:
    """
    COUNT(*) OVER() はウィンドウ関数。LIMIT をかける前の全件数を各行に付けてくれるので、
    「一覧取得」と「件数取得」を 1 クエリで済ませられる。
    """
    rows = await conn.fetch(
        f"""
        SELECT {PUBLIC_COLUMNS}, COUNT(*) OVER() AS total_count
        FROM users
        WHERE ($1::text IS NULL OR email ILIKE '%' || $1 || '%' OR display_name ILIKE '%' || $1 || '%')
        ORDER BY id
        LIMIT $2 OFFSET $3
        """,
        q,
        limit,
        offset,
    )
    total = rows[0]["total_count"] if rows else 0
    return list(rows), total


UPDATABLE = {"display_name", "role", "is_active"}


async def update(conn: asyncpg.Connection, user_id: int, fields: dict[str, Any]) -> asyncpg.Record | None:
    if not fields:
        return await get_by_id(conn, user_id)
    set_sql, values = build_update_set(fields, UPDATABLE, start=2)
    return await conn.fetchrow(
        f"UPDATE users SET {set_sql} WHERE id = $1 RETURNING {PUBLIC_COLUMNS}", user_id, *values
    )


async def update_password(conn: asyncpg.Connection, user_id: int, password_hash: str) -> None:
    await conn.execute("UPDATE users SET password_hash = $2 WHERE id = $1", user_id, password_hash)


async def delete(conn: asyncpg.Connection, user_id: int) -> bool:
    result = await conn.execute("DELETE FROM users WHERE id = $1", user_id)
    # execute の戻り値は "DELETE 1" のようなコマンドタグ文字列
    return result.endswith(" 1")


async def register_failed_login(
    conn: asyncpg.Connection, user_id: int, max_attempts: int, lock_minutes: int
) -> None:
    """
    失敗回数を +1 し、上限に達したらロックする。
    「読む → Python で計算 → 書く」だと同時リクエストで数がずれるので、1 つの UPDATE で完結させる。
    """
    await conn.execute(
        """
        UPDATE users
        SET failed_login_count = failed_login_count + 1,
            locked_until = CASE
                WHEN failed_login_count + 1 >= $2 THEN now() + make_interval(mins => $3)
                ELSE locked_until
            END
        WHERE id = $1
        """,
        user_id,
        max_attempts,
        lock_minutes,
    )


async def reset_failed_login(conn: asyncpg.Connection, user_id: int) -> None:
    await conn.execute(
        "UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = $1", user_id
    )
