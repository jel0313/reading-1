"""
ノード・インターフェースの SQL。

NODE_SELECT は 1 回のクエリで「ノード + 局舎 + エリア + 稼働状態 + 件数」をまとめて取る。
  - JOIN node_status: ビュー（004_status_views.sql）で計算した oper_state を結合
  - 相関サブクエリ: アラーム件数・IF 数・リンク数
"""
from typing import Any

import asyncpg

from app.api.sql import Where, build_update_set

NODE_SELECT = """
    SELECT n.id, n.site_id, s.code AS site_code, s.area_id, a.code AS area_code, n.hostname, n.node_type, n.layer,
           n.technology, n.vendor, n.model, n.software_version, n.mgmt_ip, n.admin_state, ns.oper_state,
           n.serial_number, n.attributes, n.version, n.created_at, n.updated_at,
           (SELECT COUNT(*) FROM alarms al WHERE al.node_id = n.id AND al.state = 'active') AS active_alarm_count,
           (SELECT COUNT(*) FROM interfaces i WHERE i.node_id = n.id) AS interface_count,
           (SELECT COUNT(*) FROM links l WHERE n.id IN (l.a_node_id, l.z_node_id)) AS link_count
    FROM nodes n
    JOIN sites s ON s.id = n.site_id
    JOIN areas a ON a.id = s.area_id
    JOIN node_status ns ON ns.node_id = n.id
"""

SORTS = {"hostname": "n.hostname", "-hostname": "n.hostname DESC", "-updated_at": "n.updated_at DESC, n.id DESC",
         "node_type": "n.layer, n.node_type, n.hostname"}


def build_filters(*, area_id: int | None, site_id: int | None, layer: str | None, node_type: str | None,
                  technology: str | None, admin_state: str | None, oper_state: str | None, q: str | None) -> Where:
    w = Where()
    if area_id:
        w.add("s.area_id = {}", area_id)
    if site_id:
        w.add("n.site_id = {}", site_id)
    if layer:
        w.add("n.layer = {}", layer)
    if node_type:
        w.add("n.node_type = {}", node_type)
    if technology:
        w.add("n.technology = {}", technology)
    if admin_state:
        w.add("n.admin_state = {}", admin_state)
    if oper_state:
        w.add("ns.oper_state = {}", oper_state)
    if q:
        if "/" in q or q.replace(".", "").isdigit():
            # IP / CIDR で検索: inet 型の「<<=（含まれる）」演算子。"10.10.1.0/24" で配下の装置をまとめて検索できる
            w.add("n.mgmt_ip <<= {}::inet", q if "/" in q else f"{q}/32")
        else:
            w.add("n.hostname ILIKE {}", f"%{q}%")
    return w


async def list_nodes(conn: asyncpg.Connection, w: Where, sort: str, limit: int, offset: int) -> tuple[list[dict], int]:
    total = await conn.fetchval(
        f"SELECT COUNT(*) FROM nodes n JOIN sites s ON s.id = n.site_id JOIN node_status ns ON ns.node_id = n.id WHERE {w.sql}",
        *w.params)
    lim, off = w.param(limit), w.param(offset)
    rows = await conn.fetch(f"{NODE_SELECT} WHERE {w.sql} ORDER BY {SORTS[sort]} LIMIT {lim} OFFSET {off}", *w.params)
    return [dict(r) for r in rows], total


async def get(conn: asyncpg.Connection, node_id: int) -> dict | None:
    row = await conn.fetchrow(NODE_SELECT + " WHERE n.id = $1", node_id)
    return dict(row) if row else None


async def insert(conn: asyncpg.Connection, d: dict[str, Any]) -> int:
    return await conn.fetchval(
        """INSERT INTO nodes (site_id, hostname, node_type, technology, vendor, model, software_version, mgmt_ip,
                              admin_state, serial_number, attributes)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) RETURNING id""",
        d["site_id"], d["hostname"], d["node_type"], d["technology"], d["vendor"], d["model"], d["software_version"],
        str(d["mgmt_ip"]), d["admin_state"], d["serial_number"], d["attributes"])


UPDATABLE = {"site_id", "vendor", "model", "software_version", "mgmt_ip", "admin_state", "serial_number", "attributes"}


async def update_if_version(conn: asyncpg.Connection, node_id: int, expected_version: int, fields: dict[str, Any]) -> bool:
    """楽観的ロック: version が一致したときだけ更新し、version を +1 する。0 行なら誰かが先に更新した。"""
    if "mgmt_ip" in fields and fields["mgmt_ip"] is not None:
        fields["mgmt_ip"] = str(fields["mgmt_ip"])
    set_sql, values = build_update_set(fields, UPDATABLE, start=3)
    extra = f"{set_sql}, " if set_sql else ""
    result = await conn.execute(
        f"UPDATE nodes SET {extra}version = version + 1 WHERE id = $1 AND version = $2", node_id, expected_version, *values)
    return result == "UPDATE 1"


async def delete(conn: asyncpg.Connection, node_id: int) -> bool:
    return await conn.execute("DELETE FROM nodes WHERE id = $1", node_id) == "DELETE 1"


INTERFACE_SELECT = """
    SELECT i.id, i.node_id, i.name, i.speed_mbps, i.description, l.id AS link_id, l.name AS link_name,
           peer.hostname AS peer_hostname
    FROM interfaces i
    LEFT JOIN links l ON i.id IN (l.a_interface_id, l.z_interface_id)
    LEFT JOIN nodes peer ON peer.id = CASE WHEN l.a_interface_id = i.id THEN l.z_node_id ELSE l.a_node_id END
"""


async def list_interfaces(conn: asyncpg.Connection, node_id: int) -> list[dict]:
    rows = await conn.fetch(INTERFACE_SELECT + " WHERE i.node_id = $1 ORDER BY i.name", node_id)
    return [dict(r) for r in rows]


async def get_interface(conn: asyncpg.Connection, interface_id: int) -> dict | None:
    row = await conn.fetchrow(INTERFACE_SELECT + " WHERE i.id = $1", interface_id)
    return dict(row) if row else None


async def insert_interface(conn: asyncpg.Connection, node_id: int, d: dict[str, Any]) -> int:
    return await conn.fetchval(
        "INSERT INTO interfaces (node_id, name, speed_mbps, description) VALUES ($1, $2, $3, $4) RETURNING id",
        node_id, d["name"], d["speed_mbps"], d["description"])


async def latest_kpi(conn: asyncpg.Connection, node_id: int) -> dict | None:
    row = await conn.fetchrow(
        """SELECT ts, cpu_pct, mem_pct, temperature_c, active_ues, prb_util_pct FROM node_kpi_samples
           WHERE node_id = $1 ORDER BY ts DESC LIMIT 1""", node_id)
    return dict(row) if row else None
