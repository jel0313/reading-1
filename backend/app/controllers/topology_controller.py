"""
トポロジー（つながり）API。

  GET /topology                        画面のネットワーク図用（ノードとリンクの一覧）
  GET /nodes/{id}/upstream             コアまでの上流経路
  GET /nodes/{id}/impact               「このノードが止まったら、どこが圏外になるか」（冗長構成を考慮）
  GET /topology/path?from=..&to=..     2 ノード間の最短経路（論理リンクも含めてたどる）
"""
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.dependencies import Conn, Reader
from app.schemas.common import errors
from app.schemas.topology import Hop, Impact, Topology
from app.services import topology_service

router = APIRouter(tags=["topology"])
Id = Annotated[int, Path(ge=1)]


@router.get("/topology", response_model=Topology)
async def topology(_: Reader, conn: Conn, area_id: Annotated[int | None, Query(ge=1)] = None,
                   include_logical: bool = True):
    """ネットワーク図用のノードとリンク。include_logical=false で論理リンク（N2/N3/S1/X2/Xn）を除く。"""
    return await topology_service.graph(conn, area_id, include_logical)


@router.get("/nodes/{node_id}/upstream", response_model=list[Hop], responses=errors(404))
async def upstream(node_id: Id, _: Reader, conn: Conn):
    """上流（z 方向）へ物理リンクをたどる。冗長構成なら複数の経路が出る。"""
    return await topology_service.upstream(conn, node_id)


@router.get("/nodes/{node_id}/impact", response_model=Impact, responses=errors(404))
async def impact(node_id: Id, _: Reader, conn: Conn):
    """「もしこのノードが止まったら」をシミュレーションする（実際には何も止めない）。"""
    return await topology_service.impact(conn, node_id)


@router.get("/topology/path", response_model=list[Hop], responses=errors(404))
async def path(_: Reader, conn: Conn, from_node: Annotated[int, Query(alias="from", ge=1)],
               to_node: Annotated[int, Query(alias="to", ge=1)], max_hops: Annotated[int, Query(ge=1, le=15)] = 10):
    """2 ノード間の最短経路（幅優先探索）。つながっていなければ 404 NO_PATH。"""
    return await topology_service.path(conn, from_node, to_node, max_hops)
