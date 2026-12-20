"""トポロジー（つながり）の計算結果のモデル。"""
from dataclasses import dataclass

from app.models.base import Model


@dataclass
class TopologyNode(Model):
    id: int
    hostname: str
    node_type: str
    layer: str
    technology: str
    site_code: str
    area_id: int
    admin_state: str
    oper_state: str
    active_alarm_count: int


@dataclass
class TopologyLink(Model):
    id: int
    name: str
    link_type: str
    a_node_id: int
    z_node_id: int
    capacity_mbps: int
    oper_state: str
    utilization_pct: float | None


@dataclass
class Topology:
    nodes: list[TopologyNode]
    links: list[TopologyLink]


@dataclass
class Hop(Model):
    """経路上の 1 ノード（depth = 出発点からの段数）。"""
    depth: int
    node_id: int
    hostname: str
    node_type: str
    oper_state: str
    via_link_id: int | None
    via_link_name: str | None


@dataclass
class ImpactHop(Hop):
    protected: bool = False     # 別経路（冗長）があって圏外にならない
    ues: int | None = None      # 直近の接続端末数


@dataclass
class Impact:
    node_id: int
    hostname: str
    impacted_nodes: list[Hop]
    impacted_by_type: dict[str, int]
    protected_nodes: int
    estimated_ues: int
