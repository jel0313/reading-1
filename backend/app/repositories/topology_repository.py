"""
トポロジー（つながり）の SQL。グラフを再帰 CTE でたどる。

【再帰 CTE の形】
  WITH RECURSIVE t AS (
      開始行                       ← 1 回だけ実行
      UNION ALL
      t の行から次の行を作る SELECT  ← 新しい行が出なくなるまで繰り返す
  )
"""
import asyncpg

from app.models.topology import Hop, ImpactHop, TopologyLink, TopologyNode

# 論理リンク: 物理的な線ではなく、装置間の制御・ユーザーデータの「論理的なつながり」（3GPP のインターフェース名）
LOGICAL_LINK_TYPES = ["n2", "n3", "n4", "s1_mme", "s1_u", "x2", "xn"]


async def list_nodes(conn: asyncpg.Connection, area_id: int | None) -> list[TopologyNode]:
    return TopologyNode.from_records(await conn.fetch(
        """SELECT n.id, n.hostname, n.node_type, n.layer, n.technology, s.code AS site_code, s.area_id, n.admin_state,
                  ns.oper_state, (SELECT COUNT(*) FROM alarms a WHERE a.node_id = n.id AND a.state = 'active') AS active_alarm_count
           FROM nodes n JOIN sites s ON s.id = n.site_id JOIN node_status ns ON ns.node_id = n.id
           WHERE ($1::bigint IS NULL OR s.area_id = $1) ORDER BY n.layer, n.hostname""", area_id))


async def list_links_between(conn: asyncpg.Connection, node_ids: list[int], include_logical: bool) -> list[TopologyLink]:
    """両端とも node_ids に含まれるリンク（＝その範囲の図に描く線）。"""
    return TopologyLink.from_records(await conn.fetch(
        """SELECT l.id, l.name, l.link_type, l.a_node_id, l.z_node_id, l.capacity_mbps, ls.oper_state,
                  ROUND(GREATEST(last.in_bps, last.out_bps) * 100.0 / (l.capacity_mbps * 1000000.0), 2)::float AS utilization_pct
           FROM links l JOIN link_status ls ON ls.link_id = l.id
           LEFT JOIN LATERAL (SELECT in_bps, out_bps FROM traffic_samples t WHERE t.link_id = l.id ORDER BY ts DESC LIMIT 1) last ON TRUE
           WHERE l.a_node_id = ANY($1::bigint[]) AND l.z_node_id = ANY($1::bigint[])
             AND ($2 OR l.link_type <> ALL ($3::text[]))""", node_ids, include_logical, LOGICAL_LINK_TYPES))


async def upstream(conn: asyncpg.Connection, node_id: int) -> list[Hop]:
    """上流（z 方向）へ物理リンクをたどる。冗長構成なら複数の経路が出る。depth 0 は自分。"""
    return Hop.from_records(await conn.fetch(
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
        """, node_id))


async def downstream_if_down(conn: asyncpg.Connection, node_id: int) -> list[ImpactHop]:
    """
    「もしこのノードが止まったら」をシミュレーションする。
    node_status ビューと同じ到達可能性の計算を、「このノードがダウンしている」と仮定して行う。
    下流のノードそれぞれについて、別の経路（冗長リンク）からコアに届くなら protected = true。
    """
    return ImpactHop.from_records(await conn.fetch(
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
        """, node_id))


async def latest_active_ues(conn: asyncpg.Connection, node_id: int) -> int | None:
    return await conn.fetchval("SELECT active_ues FROM node_kpi_samples WHERE node_id = $1 ORDER BY ts DESC LIMIT 1", node_id)


async def shortest_path(conn: asyncpg.Connection, from_node: int, to_node: int, max_hops: int) -> tuple[list[int], list[int]] | None:
    """
    幅優先探索（BFS）で最短経路を探す。リンクは向きを無視して両方向にたどる。
    nodes 配列に通ったノードを貯め、同じノードを 2 回通らないようにする（ループ防止）。
    (通るノード ID の列, 通るリンク ID の列) を返す。見つからなければ None。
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
    return (list(row["nodes"]), list(row["links"])) if row else None


async def hops_for(conn: asyncpg.Connection, node_ids: list[int], link_ids: list[int]) -> list[Hop]:
    """ノード ID の列を、表示用の Hop の列にする（i 番目のノードには i 番目のリンクを通って着く）。"""
    rows = await conn.fetch(
        """SELECT p.ord - 1 AS depth, n.id AS node_id, n.hostname, n.node_type, ns.oper_state,
                  CASE WHEN p.ord > 1 THEN ($2::bigint[])[p.ord - 1] END AS via_link_id,
                  l.name AS via_link_name
           FROM unnest($1::bigint[]) WITH ORDINALITY AS p(node_id, ord)
           JOIN nodes n ON n.id = p.node_id JOIN node_status ns ON ns.node_id = n.id
           LEFT JOIN links l ON p.ord > 1 AND l.id = ($2::bigint[])[p.ord - 1]
           ORDER BY p.ord""", node_ids, link_ids)
    return Hop.from_records(rows)
