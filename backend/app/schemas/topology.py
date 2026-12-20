"""トポロジー API の出力。"""
from pydantic import BaseModel


class TopoNode(BaseModel):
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


class TopoLink(BaseModel):
    id: int
    name: str
    link_type: str
    a_node_id: int
    z_node_id: int
    capacity_mbps: int
    oper_state: str
    utilization_pct: float | None


class Topology(BaseModel):
    nodes: list[TopoNode]
    links: list[TopoLink]


class Hop(BaseModel):
    depth: int
    node_id: int
    hostname: str
    node_type: str
    oper_state: str
    via_link_id: int | None
    via_link_name: str | None


class Impact(BaseModel):
    node_id: int
    hostname: str
    impacted_nodes: list[Hop]
    impacted_by_type: dict[str, int]
    protected_nodes: int          # 下流にあるが、冗長経路があるので圏外にならないノード数
    estimated_ues: int            # 圏外になる無線装置に、直近つながっていた端末数の合計

