"""ノード（ネットワーク装置）・インターフェースのモデル。"""
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from ipaddress import IPv4Address, IPv6Address
from typing import Any

from app.models.base import Model


@dataclass
class Node(Model):
    id: int
    site_id: int
    site_code: str
    area_id: int
    area_code: str
    hostname: str
    node_type: str
    layer: str                  # core / transport / ran（DB の生成列）
    technology: str
    vendor: str
    model: str
    software_version: str
    mgmt_ip: IPv4Address | IPv6Address
    admin_state: str            # 人が決める運用状態
    oper_state: str             # アラームとトポロジーから計算した稼働状態（ビュー node_status）
    serial_number: str | None
    attributes: dict[str, Any]
    active_alarm_count: int
    interface_count: int
    link_count: int
    version: int                # 楽観ロック用の版（ETag "v3" の 3）
    created_at: datetime
    updated_at: datetime


@dataclass
class Interface(Model):
    id: int
    node_id: int
    name: str
    speed_mbps: int
    description: str
    link_id: int | None = None
    link_name: str | None = None
    peer_hostname: str | None = None


@dataclass
class KpiSnapshot(Model):
    ts: datetime
    cpu_pct: Decimal | None
    mem_pct: Decimal | None
    temperature_c: Decimal | None
    active_ues: int | None
    prb_util_pct: Decimal | None


@dataclass
class NodeDetail(Node):
    interfaces: list[Interface] = field(default_factory=list)
    latest_kpi: KpiSnapshot | None = None


@dataclass
class BulkItemResult:
    index: int
    status: int                 # この 1 件の結果を HTTP ステータスで表す（201 / 409 / 422 …）
    hostname: str
    id: int | None = None
    error: dict[str, Any] | None = None


@dataclass
class BulkResult:
    created: int
    failed: int
    results: list[BulkItemResult]
