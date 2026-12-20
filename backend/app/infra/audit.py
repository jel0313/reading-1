"""監査ログ: 「誰が・いつ・どこから・何をしたか」を残す（不正調査・コンプライアンス対応）。"""
from typing import Any

import asyncpg

from app.core.context import get_request_id


async def audit(
    conn: asyncpg.Connection,
    action: str,
    *,
    actor_id: int | None,
    actor_type: str = "user",
    shop_id: int | None = None,
    target_type: str | None = None,
    target_id: Any = None,
    ip: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO audit_logs (actor_id, actor_type, shop_id, action, target_type, target_id, ip_address, request_id, detail)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
        """,
        actor_id, actor_type, shop_id, action, target_type,
        None if target_id is None else str(target_id), ip, get_request_id(), detail or {},
    )
