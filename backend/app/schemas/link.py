"""リンク API の入出力。"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import InputModel

LinkType = Literal["fronthaul", "midhaul", "backhaul", "aggregation", "core", "n2", "n3", "n4", "s1_mme", "s1_u", "x2", "xn", "bus"]
AdminState = Literal["in_service", "maintenance", "out_of_service"]
LinkOper = Literal["up", "degraded", "impacted", "down"]
LinkSort = Literal["name", "-utilization"]


class LinkIn(InputModel):
    link_type: LinkType
    a_interface_id: int = Field(ge=1, description="下流（無線側）のインターフェース")
    z_interface_id: int = Field(ge=1, description="上流（コア側）のインターフェース")
    capacity_mbps: int | None = Field(default=None, gt=0, description="省略時は両端の速度の小さい方")
    name: str | None = Field(default=None, min_length=1, max_length=120, description="省略時は自動生成")
    admin_state: AdminState = "in_service"
    redundancy_group: str | None = Field(default=None, max_length=50)
    description: str = Field(default="", max_length=200)


class LinkUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    capacity_mbps: int | None = Field(default=None, gt=0)
    admin_state: AdminState | None = None
    redundancy_group: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=200)


class LinkOut(BaseModel):
    id: int
    name: str
    link_type: LinkType
    a_node_id: int
    a_hostname: str
    a_interface: str
    z_node_id: int
    z_hostname: str
    z_interface: str
    capacity_mbps: int
    admin_state: AdminState
    oper_state: LinkOper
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


class LinkTypeRule(BaseModel):
    link_type: str
    a_node_types: list[str]
    z_node_types: list[str]
