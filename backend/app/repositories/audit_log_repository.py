"""監査ログ（「誰が・いつ・どこから・何をしたか」）の SQL。"""
from datetime import datetime
from typing import Any

import asyncpg

from app.core.context import get_request_id
from app.models.audit_log import AuditLog
from app.repositories.sql_builder import Where


async def add(
    conn: asyncpg.Connection,
    action: str,
    *,
    actor_id: int | None,
    actor_type: str = "user",
    target_type: str | None = None,
    target_id: Any = None,
    ip: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO audit_logs (actor_id, actor_type, action, target_type, target_id, ip_address, request_id, detail)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        """,
        actor_id, actor_type, action, target_type,
        None if target_id is None else str(target_id), ip, get_request_id(), detail or {},
    )


async def list_page(conn: asyncpg.Connection, *, action_prefix: str | None, before: tuple[datetime, int] | None,
                    limit: int) -> list[AuditLog]:
    """新しい順。before=(created_at, id) を渡すとその続き（カーソル方式）。limit 件を返す。"""
    w = Where()
    if action_prefix:
        w.add("g.action LIKE {} || '%'", action_prefix.replace("%", "").replace("_", "\\_"))
    if before:
        w.add("(g.created_at, g.id) < ({}, {})", before[0], before[1])
    lim = w.param(limit)
    rows = await conn.fetch(
        f"""SELECT g.*, CASE g.actor_type WHEN 'user' THEN u.display_name ELSE k.name END AS actor_name
            FROM audit_logs g LEFT JOIN users u ON g.actor_type = 'user' AND u.id = g.actor_id
            LEFT JOIN api_keys k ON g.actor_type = 'api_key' AND k.id = g.actor_id
            WHERE {w.sql} ORDER BY g.created_at DESC, g.id DESC LIMIT {lim}""", *w.params)
    return AuditLog.from_records(rows)
