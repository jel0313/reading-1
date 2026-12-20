"""インターフェース（ノードのポート）の SQL。"""
from typing import Any

import asyncpg

from app.models.node import Interface

# 接続先も一緒に取る: どのリンクにつながっているか・対向ノードは何か
INTERFACE_SELECT = """
    SELECT i.id, i.node_id, i.name, i.speed_mbps, i.description, l.id AS link_id, l.name AS link_name,
           peer.hostname AS peer_hostname
    FROM interfaces i
    LEFT JOIN links l ON i.id IN (l.a_interface_id, l.z_interface_id)
    LEFT JOIN nodes peer ON peer.id = CASE WHEN l.a_interface_id = i.id THEN l.z_node_id ELSE l.a_node_id END
"""


async def list_by_node(conn: asyncpg.Connection, node_id: int) -> list[Interface]:
    return Interface.from_records(await conn.fetch(INTERFACE_SELECT + " WHERE i.node_id = $1 ORDER BY i.name", node_id))


async def find_by_id(conn: asyncpg.Connection, interface_id: int) -> Interface | None:
    return Interface.from_optional(await conn.fetchrow(INTERFACE_SELECT + " WHERE i.id = $1", interface_id))


async def insert(conn: asyncpg.Connection, node_id: int, d: dict[str, Any]) -> int:
    return await conn.fetchval(
        "INSERT INTO interfaces (node_id, name, speed_mbps, description) VALUES ($1, $2, $3, $4) RETURNING id",
        node_id, d["name"], d["speed_mbps"], d["description"])


async def update(conn: asyncpg.Connection, interface_id: int, *, speed_mbps: int | None, description: str | None) -> None:
    await conn.execute(
        "UPDATE interfaces SET speed_mbps = COALESCE($2, speed_mbps), description = COALESCE($3, description) WHERE id = $1",
        interface_id, speed_mbps, description)


async def delete(conn: asyncpg.Connection, interface_id: int) -> bool:
    """リンクがつながっていると asyncpg.ForeignKeyViolationError。"""
    return await conn.execute("DELETE FROM interfaces WHERE id = $1", interface_id) == "DELETE 1"
