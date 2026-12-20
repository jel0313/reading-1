"""
トポロジー（つながり）API。グラフを SQL の再帰 CTE でたどる。

  GET /topology                        画面のネットワーク図用（ノードとリンクの一覧）
  GET /nodes/{id}/upstream             コアまでの上流経路
  GET /nodes/{id}/impact               「このノードが止まったら、どこが圏外になるか」（冗長構成を考慮）
  GET /topology/path?from=..&to=..     2 ノード間の最短経路（論理リンクも含めてたどる）

【再帰 CTE の形】
  WITH RECURSIVE t AS (
      開始行                       ← 1 回だけ実行
      UNION ALL
      t の行から次の行を作る SELECT  ← 新しい行が出なくなるまで繰り返す
  )
"""
from typing import Annotated

from fastapi import APIRouter, Path, Query
from pydantic import BaseModel

from app.api.deps import Conn, Reader
from app.api.schemas import errors
from app.core.errors import AppError, ErrorCode

router = APIRouter(tags=["topology"])
# 論理リンク: 物理的な線ではなく、装置間の制御・ユーザーデータの「論理的なつながり」（3GPP のインターフェース名）
LOGICAL_LINK_TYPES = ["n2", "n3", "n4", "s1_mme", "s1_u", "x2", "xn"]
Id = Annotated[int, Path(ge=1)]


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


@router.get("/topology", response_model=Topology)
async def topology(_: Reader, conn: Conn, area_id: Annotated[int | None, Query(ge=1)] = None,
                   include_logical: bool = True):
    nodes = await conn.fetch(
        """SELECT n.id, n.hostname, n.node_type, n.layer, n.technology, s.code AS site_code, s.area_id, n.admin_state,
                  ns.oper_state, (SELECT COUNT(*) FROM alarms a WHERE a.node_id = n.id AND a.state = 'active') AS active_alarm_count
           FROM nodes n JOIN sites s ON s.id = n.site_id JOIN node_status ns ON ns.node_id = n.id
           WHERE ($1::bigint IS NULL OR s.area_id = $1) ORDER BY n.layer, n.hostname""", area_id)
    ids = [n["id"] for n in nodes]
    links = await conn.fetch(
        """SELECT l.id, l.name, l.link_type, l.a_node_id, l.z_node_id, l.capacity_mbps, ls.oper_state,
                  ROUND(GREATEST(last.in_bps, last.out_bps) * 100.0 / (l.capacity_mbps * 1000000.0), 2)::float AS utilization_pct
           FROM links l JOIN link_status ls ON ls.link_id = l.id
           LEFT JOIN LATERAL (SELECT in_bps, out_bps FROM traffic_samples t WHERE t.link_id = l.id ORDER BY ts DESC LIMIT 1) last ON TRUE
           WHERE l.a_node_id = ANY($1::bigint[]) AND l.z_node_id = ANY($1::bigint[])
             AND ($2 OR l.link_type <> ALL ($3::text[]))""", ids, include_logical, LOGICAL_LINK_TYPES)
    return {"nodes": [dict(n) for n in nodes], "links": [dict(link) for link in links]}


@router.get("/nodes/{node_id}/upstream", response_model=list[Hop], responses=errors(404))
async def upstream(node_id: Id, _: Reader, conn: Conn):
    """上流（z 方向）へ物理リンクをたどる。冗長構成なら複数の経路が出る。"""
    if not await conn.fetchval("SELECT 1 FROM nodes WHERE id = $1", node_id):
        raise AppError(ErrorCode.NODE_NOT_FOUND)
    rows = await conn.fetch(
        """
        WITH RECURSIVE up (node_id, depth, via_link) AS (
            SELECT $1::bigint, 0, NULL::bigint
            UNION ALL
            SELECT l.z_node_id, up.depth + 1, l.id FROM links l JOIN up ON l.a_node_id = up.node_id
            WHERE is_transport_link(l.link_type) AND up.depth < 30
        ) CYCLE node_id SET is_cycle USING path
        SELECT up.depth, n.id AS node_id, n.hostname, n.node_type, ns.oper_state, up.via_link AS via_link_id, l.name AS via_link_name
        FROM up JOIN nodes n ON n.id = up.node_id JOIN node_status ns ON ns.node_id = n.id LEFT JOIN links l ON l.id = up.via_link
        WHERE NOT up.is_cycle ORDER BY up.depth, n.hostname
        """, node_id)
    return [dict(r) for r in rows]


@router.get("/nodes/{node_id}/impact", response_model=Impact, responses=errors(404))
async def impact(node_id: Id, _: Reader, conn: Conn):
    """
    「もしこのノードが止まったら」をシミュレーションする。
    node_status ビューと同じ到達可能性の計算を、「このノードがダウンしている」と仮定して行う。
    下流にあっても、別の経路（冗長リンク）からコアに届くノードは影響を受けない（protected）。
    """
    host = await conn.fetchval("SELECT hostname FROM nodes WHERE id = $1", node_id)
    if host is None:
        raise AppError(ErrorCode.NODE_NOT_FOUND)
    rows = await conn.fetch(
        """
        WITH RECURSIVE
            tlinks AS (SELECT id, a_node_id, z_node_id FROM links
                       WHERE is_transport_link(link_type) AND admin_state <> 'out_of_service'),
            reachable (node_id) AS (       -- 仮定: $1 がダウンしている世界での到達可能ノード
                SELECT n.id FROM nodes n
                WHERE NOT EXISTS (SELECT 1 FROM tlinks l WHERE l.a_node_id = n.id) AND n.id <> $1
                UNION
                SELECT l.a_node_id FROM tlinks l JOIN reachable r ON l.z_node_id = r.node_id WHERE l.a_node_id <> $1
            ),
            down (node_id, depth, via_link) AS (   -- $1 の下流（距離つき）
                SELECT $1::bigint, 0, NULL::bigint
                UNION ALL
                SELECT l.a_node_id, d.depth + 1, l.id FROM tlinks l JOIN down d ON l.z_node_id = d.node_id WHERE d.depth < 30
            ) CYCLE node_id SET is_cycle USING path,
            nearest AS (SELECT DISTINCT ON (node_id) node_id, depth, via_link FROM down
                        WHERE NOT is_cycle AND node_id <> $1 ORDER BY node_id, depth)
        SELECT nr.depth, n.id AS node_id, n.hostname, n.node_type, ns.oper_state, nr.via_link AS via_link_id,
               l.name AS via_link_name, (n.id IN (SELECT node_id FROM reachable)) AS protected,
               (SELECT active_ues FROM node_kpi_samples k WHERE k.node_id = n.id ORDER BY ts DESC LIMIT 1) AS ues
        FROM nearest nr JOIN nodes n ON n.id = nr.node_id JOIN node_status ns ON ns.node_id = n.id
        LEFT JOIN links l ON l.id = nr.via_link
        ORDER BY nr.depth, n.hostname
        """, node_id)
    impacted = [dict(r) for r in rows if not r["protected"]]
    by_type: dict[str, int] = {}
    for r in impacted:
        by_type[r["node_type"]] = by_type.get(r["node_type"], 0) + 1
    self_ues = await conn.fetchval("SELECT active_ues FROM node_kpi_samples WHERE node_id = $1 ORDER BY ts DESC LIMIT 1", node_id)
    return {"node_id": node_id, "hostname": host, "impacted_nodes": impacted, "impacted_by_type": by_type,
            "protected_nodes": len(rows) - len(impacted),
            "estimated_ues": sum(r["ues"] or 0 for r in impacted) + (self_ues or 0)}


@router.get("/topology/path", response_model=list[Hop], responses=errors(404))
async def path(_: Reader, conn: Conn, from_node: Annotated[int, Query(alias="from", ge=1)],
               to_node: Annotated[int, Query(alias="to", ge=1)], max_hops: Annotated[int, Query(ge=1, le=15)] = 10):
    """
    幅優先探索（BFS）で最短経路を探す。リンクは向きを無視して両方向にたどる。
    path 配列に通ったノードを貯め、同じノードを 2 回通らないようにする（ループ防止）。
    """
    row = await conn.fetchrow(
        """
        WITH RECURSIVE edges AS (
            SELECT id, a_node_id AS src, z_node_id AS dst FROM links
            UNION ALL
            SELECT id, z_node_id, a_node_id FROM links
        ),
        bfs (node_id, nodes, links, depth) AS (
            SELECT $1::bigint, ARRAY[$1::bigint], ARRAY[]::bigint[], 0
            UNION ALL
            SELECT e.dst, b.nodes || e.dst, b.links || e.id, b.depth + 1
            FROM bfs b JOIN edges e ON e.src = b.node_id
            WHERE NOT e.dst = ANY (b.nodes) AND b.depth < $3 AND b.node_id <> $2
        )
        SELECT nodes, links FROM bfs WHERE node_id = $2 ORDER BY depth LIMIT 1
        """, from_node, to_node, max_hops)
    if row is None:
        raise AppError(ErrorCode.NO_PATH, details=[{"from": from_node, "to": to_node, "max_hops": max_hops}])
    hops = await conn.fetch(
        """SELECT ord - 1 AS depth, n.id AS node_id, n.hostname, n.node_type, ns.oper_state
           FROM unnest($1::bigint[]) WITH ORDINALITY AS p(node_id, ord)
           JOIN nodes n ON n.id = p.node_id JOIN node_status ns ON ns.node_id = n.id ORDER BY ord""", row["nodes"])
    link_names = {r["id"]: r["name"] for r in await conn.fetch("SELECT id, name FROM links WHERE id = ANY($1::bigint[])", row["links"])}
    result = []
    for h in hops:
        lid = row["links"][h["depth"] - 1] if h["depth"] > 0 else None
        result.append({**dict(h), "via_link_id": lid, "via_link_name": link_names.get(lid)})
    return result
