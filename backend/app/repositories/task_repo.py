"""tasks / comments テーブルへの SQL。"""
from typing import Any

import asyncpg

from app.repositories._sql import build_update_set

_TASK_COLUMNS = """
    t.id, t.project_id, t.title, t.description, t.status, t.priority,
    t.assignee_id, a.display_name AS assignee_name, t.due_date, t.version,
    t.created_by, t.created_at, t.updated_at
"""

# 並び順の許可リスト: API で受け取った値 → 実際に SQL に書く文字列
# NULLS LAST: 期限なしのタスクを最後に回す
SORT_SQL = {
    "created_at": "t.created_at ASC",
    "-created_at": "t.created_at DESC",
    "due_date": "t.due_date ASC NULLS LAST",
    "-due_date": "t.due_date DESC NULLS LAST",
    "priority": "t.priority ASC",
    "-priority": "t.priority DESC",
}


async def list_tasks(
    conn: asyncpg.Connection,
    project_id: int,
    *,
    status: str | None,
    assignee_id: int | None,
    q: str | None,
    sort: str,
    limit: int,
    offset: int,
) -> tuple[list[asyncpg.Record], int]:
    """
    「任意の検索条件」の書き方の 1 例:
      ($2::text IS NULL OR t.status = $2)
    → パラメータが NULL なら条件を無視、値があれば絞り込む。
    SQL 文字列を条件ごとに組み替えなくて済むので安全で読みやすい。
    """
    order_by = SORT_SQL[sort]  # 許可リストにない値は KeyError（スキーマで弾いているので来ない）
    rows = await conn.fetch(
        f"""
        SELECT {_TASK_COLUMNS}, COUNT(*) OVER() AS total_count
        FROM tasks t
        LEFT JOIN users a ON a.id = t.assignee_id
        WHERE t.project_id = $1
          AND ($2::text   IS NULL OR t.status = $2)
          AND ($3::bigint IS NULL OR t.assignee_id = $3)
          AND ($4::text   IS NULL OR t.title ILIKE '%' || $4 || '%')
        ORDER BY {order_by}, t.id
        LIMIT $5 OFFSET $6
        """,
        project_id,
        status,
        assignee_id,
        q,
        limit,
        offset,
    )
    return list(rows), (rows[0]["total_count"] if rows else 0)


async def get_with_member_role(
    conn: asyncpg.Connection, task_id: int, user_id: int
) -> asyncpg.Record | None:
    """
    タスクと「そのタスクのプロジェクトでの自分の役割」を 1 クエリで取る。
    LEFT JOIN なので、メンバーでなければ my_role が NULL になる。
    """
    return await conn.fetchrow(
        f"""
        SELECT {_TASK_COLUMNS}, pm.role AS my_role
        FROM tasks t
        LEFT JOIN users a ON a.id = t.assignee_id
        LEFT JOIN project_members pm ON pm.project_id = t.project_id AND pm.user_id = $2
        WHERE t.id = $1
        """,
        task_id,
        user_id,
    )


async def get(conn: asyncpg.Connection, task_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow(
        f"SELECT {_TASK_COLUMNS} FROM tasks t LEFT JOIN users a ON a.id = t.assignee_id WHERE t.id = $1",
        task_id,
    )


async def create(conn: asyncpg.Connection, project_id: int, created_by: int, data: dict[str, Any]) -> int:
    return await conn.fetchval(
        """
        INSERT INTO tasks (project_id, title, description, status, priority, assignee_id, due_date, created_by)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        RETURNING id
        """,
        project_id,
        data["title"],
        data["description"],
        data["status"],
        data["priority"],
        data["assignee_id"],
        data["due_date"],
        created_by,
    )


UPDATABLE = {"title", "description", "status", "priority", "assignee_id", "due_date"}


async def update_with_version(
    conn: asyncpg.Connection, task_id: int, expected_version: int, fields: dict[str, Any]
) -> bool:
    """
    楽観的ロック（Optimistic Locking）。
    WHERE version = 期待値 の条件付き UPDATE。他の人が先に更新していれば version が
    進んでいるので 0 行更新になる → 呼び出し側で 409 を返す。
    「読んでから書くまでの間ロックを持ち続けない」ので、Web と相性が良い。
    """
    set_sql, values = build_update_set(fields, UPDATABLE, start=3)
    extra = f"{set_sql}, " if set_sql else ""
    result = await conn.execute(
        f"UPDATE tasks SET {extra}version = version + 1 WHERE id = $1 AND version = $2",
        task_id,
        expected_version,
        *values,
    )
    return result.endswith(" 1")


async def delete(conn: asyncpg.Connection, task_id: int) -> None:
    await conn.execute("DELETE FROM tasks WHERE id = $1", task_id)


# --- comments ---------------------------------------------------------------


async def list_comments(conn: asyncpg.Connection, task_id: int) -> list[asyncpg.Record]:
    return await conn.fetch(
        """
        SELECT c.id, c.task_id, c.author_id, u.display_name AS author_name, c.body, c.created_at
        FROM comments c
        JOIN users u ON u.id = c.author_id
        WHERE c.task_id = $1
        ORDER BY c.created_at, c.id
        """,
        task_id,
    )


async def create_comment(conn: asyncpg.Connection, task_id: int, author_id: int, body: str) -> asyncpg.Record:
    # CTE（WITH 句）で INSERT した結果に users を JOIN して返す
    return await conn.fetchrow(
        """
        WITH inserted AS (
            INSERT INTO comments (task_id, author_id, body) VALUES ($1, $2, $3)
            RETURNING id, task_id, author_id, body, created_at
        )
        SELECT i.id, i.task_id, i.author_id, u.display_name AS author_name, i.body, i.created_at
        FROM inserted i JOIN users u ON u.id = i.author_id
        """,
        task_id,
        author_id,
        body,
    )


async def get_comment_with_member_role(
    conn: asyncpg.Connection, comment_id: int, user_id: int
) -> asyncpg.Record | None:
    return await conn.fetchrow(
        """
        SELECT c.id, c.author_id, t.project_id, pm.role AS my_role
        FROM comments c
        JOIN tasks t ON t.id = c.task_id
        LEFT JOIN project_members pm ON pm.project_id = t.project_id AND pm.user_id = $2
        WHERE c.id = $1
        """,
        comment_id,
        user_id,
    )


async def delete_comment(conn: asyncpg.Connection, comment_id: int) -> None:
    await conn.execute("DELETE FROM comments WHERE id = $1", comment_id)
