"""ノード・インターフェース API の入出力。pydantic がリクエストの検証とレスポンスの整形を担当する。"""
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, IPvAnyAddress

from app.schemas.common import InputModel

NodeType = Literal["amf", "smf", "upf", "udm", "mme", "sgw", "pgw", "hss",
                   "core_router", "agg_router", "access_router", "cu", "du", "ru", "gnb", "enb"]
Technology = Literal["5G", "LTE", "5G/LTE", "common"]
AdminState = Literal["in_service", "maintenance", "out_of_service"]
OperState = Literal["up", "degraded", "down", "unreachable"]
Layer = Literal["core", "transport", "ran"]
NodeSort = Literal["hostname", "-hostname", "-updated_at", "node_type"]


class InterfaceIn(InputModel):
    name: str = Field(pattern=r"^[A-Za-z0-9/\-.:]{1,40}$", examples=["xe-0/0/1"])
    speed_mbps: int = Field(gt=0, le=400_000, examples=[10000])
    description: str = Field(default="", max_length=200)


class InterfaceUpdate(InputModel):
    speed_mbps: int | None = Field(default=None, gt=0, le=400_000)
    description: str | None = Field(default=None, max_length=200)


class InterfaceOut(BaseModel):
    id: int
    node_id: int
    name: str
    speed_mbps: int
    description: str
    link_id: int | None = None          # 接続中のリンク（空きなら null）
    link_name: str | None = None
    peer_hostname: str | None = None    # 対向ノード


class NodeIn(InputModel):
    site_id: int = Field(ge=1)
    hostname: str = Field(pattern=r"^[A-Z]{3}-[A-Z]{2,5}[0-9]{2,4}$", examples=["TKY-GNB0001"],
                          description="局コード3文字-種別-番号（例: TKY-GNB0001）")
    node_type: NodeType
    technology: Technology
    vendor: str = Field(min_length=1, max_length=50)
    model: str = Field(min_length=1, max_length=50)
    software_version: str = Field(default="", max_length=50)
    mgmt_ip: IPvAnyAddress = Field(examples=["10.10.1.11"])
    admin_state: AdminState = "in_service"
    serial_number: str | None = Field(default=None, max_length=50)
    attributes: dict[str, Any] = Field(default_factory=dict, description="装置ごとの追加情報（セル数・周波数帯など）")
    interfaces: list[InterfaceIn] = Field(default_factory=list, max_length=128,
                                          description="同時にインターフェースも登録できる（1 トランザクション）")


class NodeUpdate(InputModel):
    site_id: int | None = Field(default=None, ge=1)
    vendor: str | None = Field(default=None, min_length=1, max_length=50)
    model: str | None = Field(default=None, min_length=1, max_length=50)
    software_version: str | None = Field(default=None, max_length=50)
    mgmt_ip: IPvAnyAddress | None = None
    admin_state: AdminState | None = None
    serial_number: str | None = Field(default=None, max_length=50)
    attributes: dict[str, Any] | None = None


class NodeOut(BaseModel):
    id: int
    site_id: int
    site_code: str
    area_id: int
    area_code: str
    hostname: str
    node_type: NodeType
    layer: Layer
    technology: Technology
    vendor: str
    model: str
    software_version: str
    mgmt_ip: IPvAnyAddress
    admin_state: AdminState
    oper_state: OperState
    serial_number: str | None
    attributes: dict[str, Any]
    active_alarm_count: int
    interface_count: int
    link_count: int
    version: int
    created_at: datetime
    updated_at: datetime


class KpiSnapshot(BaseModel):
    ts: datetime
    cpu_pct: Decimal | None
    mem_pct: Decimal | None
    temperature_c: Decimal | None
    active_ues: int | None
    prb_util_pct: Decimal | None


class NodeDetail(NodeOut):
    interfaces: list[InterfaceOut]
    latest_kpi: KpiSnapshot | None


class BulkNodesIn(InputModel):
    items: list[NodeIn] = Field(min_length=1, max_length=500)


class BulkItemResult(BaseModel):
    index: int
    status: int                 # この 1 件の結果を HTTP ステータスで表す（201 / 409 / 422 …）
    id: int | None = None
    hostname: str
    error: dict[str, Any] | None = None


class BulkResult(BaseModel):
    created: int
    failed: int
    results: list[BulkItemResult]
