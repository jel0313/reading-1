"""アラームのモデル。"""
from dataclasses import dataclass, field
from datetime import datetime

from app.models.base import Model


@dataclass
class AlarmType(Model):
    code: str
    description: str
    source_type: str            # node / link
    default_severity: str
    is_root_cause: bool         # 装置ダウン・リンク断など「下流の障害の原因になる」種別


@dataclass
class Alarm(Model):
    id: int
    node_id: int | None
    link_id: int | None
    source_type: str
    source_name: str
    site_code: str
    area_code: str
    alarm_type: str
    type_description: str
    is_root_cause: bool
    severity: str
    state: str                  # active / cleared
    message: str
    origin: str                 # ems / threshold / manual
    first_seen_at: datetime
    last_seen_at: datetime
    occurrence_count: int
    cleared_at: datetime | None
    acknowledged_at: datetime | None
    acknowledged_by_name: str | None
    masked: bool                # 今この瞬間、障害マスクにかかっているか（保存せず毎回計算）
    active_mask_id: int | None
    suppressed_by: int | None   # 根本原因アラームの ID
    child_count: int            # このアラームが抑止している派生アラームの数
    sev_rank: int = 0           # 並び替え・カーソル用（API には出さない）


@dataclass
class AlarmEvent(Model):
    event: str
    actor_name: str | None
    note: str
    created_at: datetime


@dataclass
class AlarmDetail(Alarm):
    events: list[AlarmEvent] = field(default_factory=list)
    root_cause: Alarm | None = None
    children: list[Alarm] = field(default_factory=list)


@dataclass
class RaiseResult:
    """発報の結果。is_new=False なら既存の発生中アラームに集約された。"""
    alarm_id: int
    is_new: bool


@dataclass
class BatchResult:
    processed: int
    failed: int
    results: list[dict]


@dataclass
class AlarmSource(Model):
    """アラームの発生元だけ（根本原因の再判定に使う）。"""
    id: int
    node_id: int | None
    link_id: int | None


@dataclass
class UpsertedAlarm(Model):
    id: int
    node_id: int | None
    link_id: int | None
    mask_id: int | None
    inserted: bool              # True = 新しい行 / False = 既存の発生中アラームに集約


@dataclass
class AlarmFilter:
    """一覧・CSV 出力の検索条件。"""
    state: str | None = "active"
    min_severity: str | None = None
    alarm_type: str | None = None
    source_type: str | None = None
    node_id: int | None = None
    link_id: int | None = None
    area_id: int | None = None
    site_id: int | None = None
    origin: str | None = None
    include_masked: bool = False
    include_suppressed: bool = False
    unacked_only: bool = False
    since: datetime | None = None
    q: str | None = None
