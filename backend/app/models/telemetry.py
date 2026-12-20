"""観測データ（トラフィック・KPI）としきい値のモデル。"""
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from app.models.base import Model


@dataclass
class TrafficRow:
    """取り込む 1 行（存在確認済みのリンク ID に解決したもの）。"""
    link_id: int
    ts: datetime
    in_bps: int
    out_bps: int
    in_errors: int
    out_errors: int
    packets: int


@dataclass
class KpiRow:
    node_id: int
    ts: datetime
    cpu_pct: Decimal | None
    mem_pct: Decimal | None
    temperature_c: Decimal | None
    active_ues: int | None
    prb_util_pct: Decimal | None


@dataclass
class IngestResult:
    accepted: int
    inserted: int
    updated: int                # 同じ (対象, 時刻) の再送で上書きされた件数
    rejected: list[dict] = field(default_factory=list)
    alarms_raised: list[int] = field(default_factory=list)
    alarms_cleared: list[int] = field(default_factory=list)


@dataclass
class TrafficPoint(Model):
    t: datetime
    in_bps_avg: int
    in_bps_max: int
    out_bps_avg: int
    out_bps_max: int
    utilization_max_pct: float
    errors: int
    samples: int


@dataclass
class TrafficSummary(Model):
    samples: int
    p95_bps: int | None
    max_bps: int | None
    avg_bps: int | None
    p95_utilization_pct: float | None = None


@dataclass
class TrafficSeries:
    link_id: int
    capacity_mbps: int
    bucket: str
    points: list[TrafficPoint]
    summary: TrafficSummary


@dataclass
class KpiPoint(Model):
    t: datetime
    cpu_pct: float | None
    mem_pct: float | None
    temperature_c: float | None
    active_ues: int | None
    prb_util_pct: float | None


@dataclass
class TopLink(Model):
    link_id: int
    name: str
    link_type: str
    capacity_mbps: int
    avg_utilization_pct: float
    max_utilization_pct: float
    errors: int


@dataclass
class Threshold(Model):
    metric: str
    alarm_type: str
    warning: Decimal
    critical: Decimal
    updated_at: datetime
