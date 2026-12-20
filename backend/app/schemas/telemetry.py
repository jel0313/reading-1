"""観測データ（トラフィック・KPI）API の入出力。"""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import InputModel

Bucket = Literal["1m", "5m", "15m", "1h", "1d"]


class TrafficSample(InputModel):
    link_id: int | None = Field(default=None, ge=1)
    link_name: str | None = Field(default=None, max_length=120)
    ts: datetime
    in_bps: int = Field(ge=0)
    out_bps: int = Field(ge=0)
    in_errors: int = Field(default=0, ge=0)
    out_errors: int = Field(default=0, ge=0)
    packets: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def check(self) -> "TrafficSample":
        if (self.link_id is None) == (self.link_name is None):
            raise ValueError("link_id か link_name のどちらか一方を指定してください。")
        if self.ts.tzinfo is None:
            raise ValueError("ts はタイムゾーン付きで指定してください（例: 2026-12-20T10:00:00Z）。")
        return self


class TrafficBatch(InputModel):
    samples: list[TrafficSample] = Field(min_length=1)


class KpiSample(InputModel):
    node_id: int | None = Field(default=None, ge=1)
    hostname: str | None = Field(default=None, max_length=30)
    ts: datetime
    cpu_pct: Decimal | None = Field(default=None, ge=0, le=100)
    mem_pct: Decimal | None = Field(default=None, ge=0, le=100)
    temperature_c: Decimal | None = Field(default=None, ge=-50, le=150)
    active_ues: int | None = Field(default=None, ge=0)
    prb_util_pct: Decimal | None = Field(default=None, ge=0, le=100)

    @model_validator(mode="after")
    def check(self) -> "KpiSample":
        if (self.node_id is None) == (self.hostname is None):
            raise ValueError("node_id か hostname のどちらか一方を指定してください。")
        if self.ts.tzinfo is None:
            raise ValueError("ts はタイムゾーン付きで指定してください。")
        return self


class KpiBatch(InputModel):
    samples: list[KpiSample] = Field(min_length=1)


class IngestResult(BaseModel):
    accepted: int
    inserted: int
    updated: int            # 同じ (対象, 時刻) の再送で上書きされた件数
    rejected: list[dict]    # 受け付けなかった行（存在しない設備など）
    alarms_raised: list[int]
    alarms_cleared: list[int]


class SeriesPoint(BaseModel):
    t: datetime
    in_bps_avg: int
    in_bps_max: int
    out_bps_avg: int
    out_bps_max: int
    utilization_max_pct: float
    errors: int
    samples: int            # バケット内のサンプル数。少ない＝収集が抜けている（グラフの「欠け」の判断に使う）


class TrafficSummary(BaseModel):
    samples: int
    p95_bps: int | None
    max_bps: int | None
    avg_bps: int | None
    p95_utilization_pct: float | None


class TrafficSeries(BaseModel):
    link_id: int
    capacity_mbps: int
    bucket: str
    points: list[SeriesPoint]
    summary: TrafficSummary


class KpiPoint(BaseModel):
    t: datetime
    cpu_pct: float | None
    mem_pct: float | None
    temperature_c: float | None
    active_ues: int | None
    prb_util_pct: float | None


class TopLink(BaseModel):
    link_id: int
    name: str
    link_type: str
    capacity_mbps: int
    avg_utilization_pct: float
    max_utilization_pct: float
    errors: int

