"""リンク（ノード間の接続）のモデル。"""
from dataclasses import dataclass
from datetime import datetime

from app.models.base import Model


@dataclass
class Link(Model):
    id: int
    name: str
    link_type: str
    a_node_id: int              # a 端 = 下流（無線側）
    a_hostname: str
    a_interface: str
    z_node_id: int              # z 端 = 上流（コア側）
    z_hostname: str
    z_interface: str
    capacity_mbps: int
    admin_state: str
    oper_state: str             # ビュー link_status で計算
    redundancy_group: str | None
    description: str
    in_bps: int | None          # 最新の観測値
    out_bps: int | None
    utilization_pct: float | None
    last_sample_at: datetime | None
    active_alarm_count: int
    version: int
    created_at: datetime
    updated_at: datetime


@dataclass
class LinkEnd(Model):
    """リンクの片端（インターフェース + そのノード）。登録時の検証に使う。"""
    id: int                     # インターフェース ID
    name: str                   # インターフェース名
    speed_mbps: int
    node_id: int
    hostname: str
    node_type: str


@dataclass
class LinkTypeRule(Model):
    link_type: str
    a_node_types: list[str]
    z_node_types: list[str]
