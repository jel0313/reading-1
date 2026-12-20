"""監査ログを残す（サービスから使う薄いラッパー）。"""
from typing import Any

import asyncpg

from app.models.actor import Actor
from app.repositories import audit_log_repository


async def record(conn: asyncpg.Connection, actor: Actor, action: str, *, target_type: str | None = None,
                 target_id: Any = None, detail: dict[str, Any] | None = None) -> None:
    await audit_log_repository.add(conn, action, actor_id=actor.id, actor_type=actor.kind, target_type=target_type,
                                   target_id=target_id, ip=actor.ip, detail=detail)
