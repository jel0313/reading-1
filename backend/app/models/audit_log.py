"""監査ログのモデル。"""
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.models.base import Model


@dataclass
class AuditLog(Model):
    id: int
    actor_id: int | None
    actor_type: str
    actor_name: str | None
    action: str
    target_type: str | None
    target_id: str | None
    ip_address: str | None
    request_id: str | None
    detail: dict[str, Any]
    created_at: datetime
