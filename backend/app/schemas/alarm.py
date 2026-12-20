"""アラーム API の入出力。"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import InputModel

Severity = Literal["critical", "major", "minor", "warning"]
AlarmSort = Literal["severity", "-last_seen"]


class SourceIn(InputModel):
    """対象設備。ID か名前のどちらかで指定する。"""
    node_id: int | None = Field(default=None, ge=1)
    hostname: str | None = Field(default=None, max_length=30)
    link_id: int | None = Field(default=None, ge=1)
    link_name: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def one_source(self) -> "SourceIn":
        node = self.node_id is not None or self.hostname is not None
        link = self.link_id is not None or self.link_name is not None
        if node == link:
            raise ValueError("ノード（node_id / hostname）かリンク（link_id / link_name）のどちらか一方を指定してください。")
        return self


class AlarmIn(SourceIn):
    alarm_type: str = Field(pattern=r"^[A-Z_]{3,40}$", examples=["LINK_DOWN"])
    severity: Severity | None = Field(default=None, description="省略時は種別ごとの既定値")
    message: str = Field(default="", max_length=500)
    observed_at: datetime | None = Field(default=None, description="装置側で検知した時刻（省略時は受信時刻）")


class ClearIn(SourceIn):
    alarm_type: str = Field(pattern=r"^[A-Z_]{3,40}$")
    observed_at: datetime | None = None
    note: str = Field(default="", max_length=500)


class BatchEvent(AlarmIn):
    action: Literal["raise", "clear"] = "raise"


class BatchIn(InputModel):
    events: list[BatchEvent] = Field(min_length=1, max_length=1000)


class NoteIn(InputModel):
    note: str = Field(default="", max_length=1000)


class CommentIn(InputModel):
    note: str = Field(min_length=1, max_length=1000)


class BulkAckIn(InputModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class AlarmOut(BaseModel):
    id: int
    node_id: int | None
    link_id: int | None
    source_type: Literal["node", "link"]
    source_name: str
    site_code: str
    area_code: str
    alarm_type: str
    type_description: str
    is_root_cause: bool
    severity: Severity
    state: Literal["active", "cleared"]
    message: str
    origin: str
    first_seen_at: datetime
    last_seen_at: datetime
    occurrence_count: int
    cleared_at: datetime | None
    acknowledged_at: datetime | None
    acknowledged_by_name: str | None
    masked: bool                     # 今この瞬間、障害マスクにかかっているか
    active_mask_id: int | None
    suppressed_by: int | None        # 根本原因アラームの ID
    child_count: int                 # このアラームが抑止している派生アラームの数


class AlarmEventOut(BaseModel):
    event: str
    actor_name: str | None
    note: str
    created_at: datetime


class AlarmDetail(AlarmOut):
    events: list[AlarmEventOut]
    root_cause: AlarmOut | None
    children: list[AlarmOut]


class AlarmTypeOut(BaseModel):
    code: str
    description: str
    source_type: str
    default_severity: str
    is_root_cause: bool
