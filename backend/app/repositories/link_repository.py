"""リンク（ノード間の接続）の SQL。"""
from typing import Any

import asyncpg

from app.models.link import Link, LinkEnd, LinkTypeRule
from app.repositories.sql_builder import Where, build_update_set

# 最新サンプルは LATERAL サブクエリで「リンクごとに 1 行」だけ取る（主キー (link_id, ts) のインデックスが効く）
LINK_SELECT = """
    SELECT l.id, l.name, l.link_type, l.a_node_id, an.hostname AS a_hostname, ai.name AS a_interface,
           l.z_node_id, zn.hostname AS z_hostname, zi.name AS z_interface, l.capacity_mbps, l.admin_state,
           ls.oper_state, l.redundancy_group, l.description, l.version, l.created_at, l.updated_at,
           last.in_bps, last.out_bps, last.ts AS last_sample_at,
           ROUND(GREATEST(last.in_bps, last.out_bps) * 100.0 / (l.capacity_mbps * 1000000.0), 2)::float AS utilization_pct,
           (SELECT COUNT(*) FROM alarms al WHERE al.link_id = l.id AND al.state = 'active') AS active_alarm_count
    FROM links l
    JOIN nodes an ON an.id = l.a_node_id JOIN interfaces ai ON ai.id = l.a_interface_id
    JOIN nodes zn ON zn.id = l.z_node_id JOIN interfaces zi ON zi.id = l.z_interface_id
    JOIN link_status ls ON ls.link_id = l.id
    LEFT JOIN LATERAL (
        SELECT ts, in_bps, out_bps FROM traffic_samples t WHERE t.link_id = l.id ORDER BY ts DESC LIMIT 1
    ) last ON TRUE
"""
SORTS = {"name": "x.name", "-utilization": "x.utilization_pct DESC NULLS LAST, x.id"}
UPDATABLE = {"name", "capacity_mbps", "admin_state", "redundancy_group", "description"}


async def list_page(conn: asyncpg.Connection, *, link_type: str | None = None, node_id: int | None = None,
                    area_id: int | None = None, oper_state: str | None = None, min_utilization: float | None = None,
                    q: str | None = None, sort: str = "name", limit: int = 50, offset: int = 0) -> tuple[list[Link], int]:
    w = Where()
    if link_type:
        w.add("l.link_type = {}", link_type)
    if node_id:
        w.add("{} IN (l.a_node_id, l.z_node_id)", node_id)
    if area_id:
        w.add("EXISTS (SELECT 1 FROM sites s WHERE s.id IN (an.site_id, zn.site_id) AND s.area_id = {})", area_id)
    if oper_state:
        w.add("ls.oper_state = {}", oper_state)
    if q:
        w.add("l.name ILIKE {}", f"%{q}%")
    # 使用率は計算列なので、内側の SELECT を包んで外側で絞り込む
    base = f"SELECT * FROM ({LINK_SELECT} WHERE {w.sql}) x"
    outer = Where()
    outer.params = list(w.params)
    if min_utilization is not None:
        outer.add("x.utilization_pct >= {}", min_utilization)
    total = await conn.fetchval(f"SELECT COUNT(*) FROM ({base} WHERE {outer.sql}) c", *outer.params)
    lim, off = outer.param(limit), outer.param(offset)
    rows = await conn.fetch(f"{base} WHERE {outer.sql} ORDER BY {SORTS[sort]} LIMIT {lim} OFFSET {off}", *outer.params)
    return Link.from_records(rows), total


async def find_by_id(conn: asyncpg.Connection, link_id: int) -> Link | None:
    return Link.from_optional(await conn.fetchrow(LINK_SELECT + " WHERE l.id = $1", link_id))


async def find_id(conn: asyncpg.Connection, *, link_id: int | None, name: str | None) -> int | None:
    return await conn.fetchval("SELECT id FROM links WHERE id = $1 OR name = $2", link_id, name)


async def find_capacities(conn: asyncpg.Connection, *, ids: list[int], names: list[str]) -> dict[int, tuple[str, int]]:
    """{リンク ID: (名前, 容量 Mbps)}。観測データの取り込みで、送られてきた ID・名前をまとめて確認する。"""
    rows = await conn.fetch("SELECT id, name, capacity_mbps FROM links WHERE id = ANY($1::bigint[]) OR name = ANY($2::text[])",
                            ids, names)
    return {r["id"]: (r["name"], r["capacity_mbps"]) for r in rows}


async def capacity(conn: asyncpg.Connection, link_id: int) -> int | None:
    return await conn.fetchval("SELECT capacity_mbps FROM links WHERE id = $1", link_id)


async def max_capacity(conn: asyncpg.Connection, link_id: int) -> int | None:
    """両端のインターフェースの速度の小さい方（リンク容量の上限）。"""
    return await conn.fetchval(
        "SELECT LEAST(ai.speed_mbps, zi.speed_mbps) FROM links l JOIN interfaces ai ON ai.id = l.a_interface_id "
        "JOIN interfaces zi ON zi.id = l.z_interface_id WHERE l.id = $1", link_id)


async def find_ends(conn: asyncpg.Connection, interface_ids: list[int]) -> dict[int, LinkEnd]:
    """{インターフェース ID: 端の情報（そのノードの種別など）}。"""
    rows = await conn.fetch(
        """SELECT i.id, i.name, i.speed_mbps, n.id AS node_id, n.hostname, n.node_type
           FROM interfaces i JOIN nodes n ON n.id = i.node_id WHERE i.id = ANY($1::bigint[])""", interface_ids)
    return {r["id"]: LinkEnd.from_record(r) for r in rows}


async def is_allowed(conn: asyncpg.Connection, link_type: str, a_node_type: str, z_node_type: str) -> bool:
    return await conn.fetchval(
        "SELECT EXISTS (SELECT 1 FROM link_type_rules WHERE link_type = $1 AND a_node_type = $2 AND z_node_type = $3)",
        link_type, a_node_type, z_node_type)


async def list_rules(conn: asyncpg.Connection, link_type: str | None = None) -> list[LinkTypeRule]:
    """種別ごとに「A 端・Z 端に置ける装置の種類」をまとめる（array_agg で配列にする）。"""
    rows = await conn.fetch(
        """SELECT link_type, array_agg(DISTINCT a_node_type) AS a_node_types, array_agg(DISTINCT z_node_type) AS z_node_types
           FROM link_type_rules WHERE ($1::text IS NULL OR link_type = $1) GROUP BY link_type ORDER BY link_type""",
        link_type)
    return LinkTypeRule.from_records(rows)


async def insert(conn: asyncpg.Connection, *, name: str, link_type: str, a: LinkEnd, z: LinkEnd, capacity_mbps: int,
                 admin_state: str, redundancy_group: str | None, description: str) -> int:
    """
    インターフェースが別のリンクで使用中ならトリガーが asyncpg.UniqueViolationError（constraint 'links_interface_in_use'）、
    名前の重複は UniqueViolationError、両端が同じなら CheckViolationError。
    """
    return await conn.fetchval(
        """INSERT INTO links (name, link_type, a_node_id, a_interface_id, z_node_id, z_interface_id, capacity_mbps,
                              admin_state, redundancy_group, description)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING id""",
        name, link_type, a.node_id, a.id, z.node_id, z.id, capacity_mbps, admin_state, redundancy_group, description)


async def update_if_version(conn: asyncpg.Connection, link_id: int, expected_version: int, fields: dict[str, Any]) -> bool:
    """楽観的ロック: version が一致したときだけ更新して +1。0 行なら誰かが先に更新した（または存在しない）。"""
    set_sql, values = build_update_set(fields, UPDATABLE, start=3)
    extra = f"{set_sql}, " if set_sql else ""
    result = await conn.execute(f"UPDATE links SET {extra}version = version + 1 WHERE id = $1 AND version = $2",
                                link_id, expected_version, *values)
    return result == "UPDATE 1"


async def delete(conn: asyncpg.Connection, link_id: int) -> bool:
    return await conn.execute("DELETE FROM links WHERE id = $1", link_id) == "DELETE 1"
