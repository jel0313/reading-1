"""audit_logs テーブルへの SQL。"""
from typing import Any

import asyncpg


async def write(
    conn: asyncpg.Connection,
    *,
    action: str,
    user_id: int | None,
    target_type: str | None = None,
    target_id: str | int | None = None,
    ip_address: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO audit_logs (user_id, action, target_type, target_id, ip_address, detail)
        VALUES ($1, $2, $3, $4, $5, $6)
        """,
        user_id,
        action,
        target_type,
        None if target_id is None else str(target_id),
        ip_address,
        detail or {},
    )
