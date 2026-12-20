"""projects / project_members テーブルへの SQL。"""
from typing import Any

import asyncpg

from app.repositories._sql import build_update_set

# 自分の役割(my_role) とタスク件数(task_count) も一緒に返す SELECT。
# - JOIN project_members で「自分がメンバーのプロジェクト」に絞る
# - 相関サブクエリでタスク件数を数える
_SELECT_FOR_USER = """
    SELECT p.id, p.name, p.description, p.owner_id, p.created_at, p.updated_at,
           pm.role AS my_role,
           (SELECT COUNT(*) FROM tasks t WHERE t.project_id = p.id) AS task_count
    FROM projects p
    JOIN project_members pm ON pm.project_id = p.id AND pm.user_id = $1
"""


async def list_for_user(
    conn: asyncpg.Connection, user_id: int, *, limit: int, offset: int
) -> tuple[list[asyncpg.Record], int]:
    rows = await conn.fetch(
        f"""
        SELECT *, COUNT(*) OVER() AS total_count FROM ({_SELECT_FOR_USER}) AS sub
        ORDER BY updated_at DESC
        LIMIT $2 OFFSET $3
        """,
        user_id,
        limit,
        offset,
    )
    return list(rows), (rows[0]["total_count"] if rows else 0)


async def get_for_user(conn: asyncpg.Connection, project_id: int, user_id: int) -> asyncpg.Record | None:
    """メンバーでなければ None（＝存在しないのと同じ扱い）。"""
    return await conn.fetchrow(f"{_SELECT_FOR_USER} WHERE p.id = $2", user_id, project_id)


async def get_member_role(conn: asyncpg.Connection, project_id: int, user_id: int) -> str | None:
    return await conn.fetchval(
        "SELECT role FROM project_members WHERE project_id = $1 AND user_id = $2", project_id, user_id
    )


async def create(conn: asyncpg.Connection, *, name: str, description: str, owner_id: int) -> int:
    return await conn.fetchval(
        "INSERT INTO projects (name, description, owner_id) VALUES ($1, $2, $3) RETURNING id",
        name,
        description,
        owner_id,
    )


UPDATABLE = {"name", "description"}


async def update(conn: asyncpg.Connection, project_id: int, fields: dict[str, Any]) -> None:
    if not fields:
        return
    set_sql, values = build_update_set(fields, UPDATABLE, start=2)
    await conn.execute(f"UPDATE projects SET {set_sql} WHERE id = $1", project_id, *values)


async def delete(conn: asyncpg.Connection, project_id: int) -> None:
    # tasks, project_members, comments は ON DELETE CASCADE で一緒に消える
    await conn.execute("DELETE FROM projects WHERE id = $1", project_id)


async def add_member(conn: asyncpg.Connection, project_id: int, user_id: int, role: str = "member") -> None:
    await conn.execute(
        "INSERT INTO project_members (project_id, user_id, role) VALUES ($1, $2, $3)",
        project_id,
        user_id,
        role,
    )


async def remove_member(conn: asyncpg.Connection, project_id: int, user_id: int) -> bool:
    result = await conn.execute(
        "DELETE FROM project_members WHERE project_id = $1 AND user_id = $2", project_id, user_id
    )
    return result.endswith(" 1")


async def list_members(conn: asyncpg.Connection, project_id: int) -> list[asyncpg.Record]:
    return await conn.fetch(
        """
        SELECT u.id AS user_id, u.email, u.display_name, pm.role, pm.joined_at
        FROM project_members pm
        JOIN users u ON u.id = pm.user_id
        WHERE pm.project_id = $1
        ORDER BY pm.role DESC, pm.joined_at  -- owner を先頭に
        """,
        project_id,
    )


async def stats(conn: asyncpg.Connection, project_id: int) -> asyncpg.Record:
    """
    集計クエリの例。FILTER 句で「条件付き COUNT」を 1 回のスキャンで計算する。
    （GROUP BY status でも良いが、0 件のステータスが行として出ない点に注意）
    """
    return await conn.fetchrow(
        """
        SELECT
            COUNT(*) FILTER (WHERE status = 'todo')  AS todo,
            COUNT(*) FILTER (WHERE status = 'doing') AS doing,
            COUNT(*) FILTER (WHERE status = 'done')  AS done,
            COUNT(*) FILTER (WHERE status <> 'done' AND due_date < CURRENT_DATE) AS overdue
        FROM tasks
        WHERE project_id = $1
        """,
        project_id,
    )
