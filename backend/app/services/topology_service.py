"""トポロジー（つながり）の業務ロジック。重い計算は SQL の再帰 CTE（topology_repository）で行う。"""
import asyncpg

from app.core.errors import AppError, ErrorCode
from app.models.topology import Hop, Impact, Topology
from app.repositories import node_repository, topology_repository


async def graph(conn: asyncpg.Connection, area_id: int | None, include_logical: bool) -> Topology:
    nodes = await topology_repository.list_nodes(conn, area_id)
    links = await topology_repository.list_links_between(conn, [n.id for n in nodes], include_logical)
    return Topology(nodes=nodes, links=links)


async def _require_node(conn: asyncpg.Connection, node_id: int) -> str:
    node = await node_repository.find_by_id(conn, node_id)
    if node is None:
        raise AppError(ErrorCode.NODE_NOT_FOUND)
    return node.hostname


async def upstream(conn: asyncpg.Connection, node_id: int) -> list[Hop]:
    await _require_node(conn, node_id)
    return await topology_repository.upstream(conn, node_id)


async def impact(conn: asyncpg.Connection, node_id: int) -> Impact:
    """「このノードが止まったら、どこが圏外になるか」。別経路で生き残る装置は数えない（protected）。"""
    hostname = await _require_node(conn, node_id)
    downstream = await topology_repository.downstream_if_down(conn, node_id)
    impacted = [h for h in downstream if not h.protected]
    by_type: dict[str, int] = {}
    for h in impacted:
        by_type[h.node_type] = by_type.get(h.node_type, 0) + 1
    self_ues = await topology_repository.latest_active_ues(conn, node_id)
    return Impact(node_id=node_id, hostname=hostname, impacted_nodes=impacted, impacted_by_type=by_type,
                  protected_nodes=len(downstream) - len(impacted),
                  estimated_ues=sum(h.ues or 0 for h in impacted) + (self_ues or 0))


async def path(conn: asyncpg.Connection, from_node: int, to_node: int, max_hops: int) -> list[Hop]:
    found = await topology_repository.shortest_path(conn, from_node, to_node, max_hops)
    if found is None:
        raise AppError(ErrorCode.NO_PATH, details=[{"from": from_node, "to": to_node, "max_hops": max_hops}])
    return await topology_repository.hops_for(conn, *found)
