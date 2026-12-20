"""通知の作成（DB 保存 ＋ Redis Pub/Sub でリアルタイム配信）。"""
import logging
from typing import Any

import asyncpg

from app.infra.pubsub import publish_to_user

logger = logging.getLogger(__name__)


async def notify(conn: asyncpg.Connection, user_id: int, type_: str, title: str, body: str = "",
                 data: dict[str, Any] | None = None) -> None:
    row = await conn.fetchrow(
        "INSERT INTO notifications (user_id, type, title, body, data) VALUES ($1, $2, $3, $4, $5) RETURNING id, created_at",
        user_id, type_, title, body, data or {},
    )
    try:
        await publish_to_user(user_id, {"kind": "notification", "id": row["id"], "type": type_, "title": title,
                                        "body": body, "data": data or {}, "created_at": row["created_at"]})
    except Exception:
        # リアルタイム配信に失敗しても、DB には残っているので次に一覧を開けば見える（劣化運転）
        logger.warning("realtime publish failed", extra={"extra_fields": {"user_id": user_id}})


async def shop_staff_ids(conn: asyncpg.Connection, shop_id: int, roles: tuple[str, ...] = ("owner", "manager")) -> list[int]:
    rows = await conn.fetch("SELECT user_id FROM shop_members WHERE shop_id = $1 AND role = ANY($2::text[])", shop_id, list(roles))
    return [r["user_id"] for r in rows]
