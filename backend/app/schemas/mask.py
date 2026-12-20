"""障害マスク API の入出力。"""
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import InputModel

ScopeType = Literal["area", "site", "node", "link"]
MaskStatusFilter = Literal["active", "scheduled", "ended", "cancelled", "current", "all"]
MAX_DURATION = timedelta(days=14)


class MaskIn(InputModel):
    name: str = Field(min_length=1, max_length=100, examples=["新宿局 伝送装置更改工事"])
    scope_type: ScopeType
    scope_id: int = Field(ge=1)
    alarm_types: list[str] | None = Field(default=None, max_length=20)
    severities: list[Literal["critical", "major", "minor", "warning"]] | None = None
    starts_at: datetime | None = Field(default=None, description="省略時は今すぐ")
    ends_at: datetime
    reason: str = Field(min_length=1, max_length=500)
    ticket_no: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def check_period(self) -> "MaskIn":
        start = self.starts_at or datetime.now(timezone.utc)
        if self.ends_at.tzinfo is None or (self.starts_at and self.starts_at.tzinfo is None):
            raise ValueError("日時はタイムゾーン付き（例: 2026-12-21T01:00:00+09:00）で指定してください。")
        if self.ends_at <= start:
            raise ValueError("ends_at は starts_at より後にしてください。")
        if self.ends_at - start > MAX_DURATION:
            raise ValueError("マスク期間は最長 14 日です（長期の停止は設備の admin_state を変更してください）。")
        return self


class MaskUpdate(InputModel):
    ends_at: datetime | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=500)


class MaskOut(BaseModel):
    id: int
    name: str
    scope_type: ScopeType
    scope_id: int
    scope_name: str
    alarm_types: list[str] | None
    severities: list[str] | None
    starts_at: datetime
    ends_at: datetime
    reason: str
    ticket_no: str | None
    status: Literal["scheduled", "active", "ended", "cancelled"]
    created_by_name: str | None
    cancelled_at: datetime | None
    created_at: datetime
    masked_alarm_count: int   # 今このマスクで隠れている発生中アラーム数


class MaskedAlarmOut(BaseModel):
    id: int
    alarm_type: str
    severity: str
    source_name: str


class PreviewOut(BaseModel):
    affected_nodes: int
    affected_links: int
    active_alarms_to_mask: int
    sample_alarms: list[MaskedAlarmOut]
