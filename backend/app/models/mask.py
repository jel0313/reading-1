"""障害マスクのモデル。"""
from dataclasses import dataclass
from datetime import datetime

from app.models.base import Model


@dataclass
class Mask(Model):
    id: int
    name: str
    scope_type: str             # area / site / node / link
    scope_id: int
    scope_name: str
    alarm_types: list[str] | None
    severities: list[str] | None
    starts_at: datetime
    ends_at: datetime
    reason: str
    ticket_no: str | None
    status: str                 # scheduled / active / ended / cancelled（保存せず毎回計算）
    created_by_name: str | None
    cancelled_at: datetime | None
    created_at: datetime
    masked_alarm_count: int


@dataclass
class MaskedAlarm(Model):
    id: int
    alarm_type: str
    severity: str
    source_name: str


@dataclass
class MaskPreview:
    affected_nodes: int
    affected_links: int
    active_alarms_to_mask: int
    sample_alarms: list[MaskedAlarm]
