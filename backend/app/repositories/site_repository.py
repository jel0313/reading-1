"""局舎の SQL。"""
from typing import Any

import asyncpg

from app.models.facility import Site
from app.repositories.sql_builder import Where, build_update_set

# COUNT(*) OVER(): 絞り込み後の全件数を、各行に付けて 1 回のクエリで取る（ウィンドウ関数）
SITE_SELECT = """
    SELECT s.*, a.code AS area_code, (SELECT COUNT(*) FROM nodes n WHERE n.site_id = s.id) AS node_count,
           COUNT(*) OVER() AS total_count
    FROM sites s JOIN areas a ON a.id = s.area_id
"""
UPDATABLE = {"name", "address", "latitude", "longitude"}


async def list_page(conn: asyncpg.Connection, *, area_id: int | None, site_type: str | None, q: str | None,
                    limit: int, offset: int) -> tuple[list[Site], int]:
    w = Where()
    if area_id:
        w.add("s.area_id = {}", area_id)
    if site_type:
        w.add("s.site_type = {}", site_type)
    if q:
        w.add("(s.code ILIKE {} OR s.name ILIKE {})", f"%{q}%", f"%{q}%")
    lim, off = w.param(limit), w.param(offset)
    rows = await conn.fetch(f"{SITE_SELECT} WHERE {w.sql} ORDER BY s.code LIMIT {lim} OFFSET {off}", *w.params)
    total = rows[0]["total_count"] if rows else 0
    return Site.from_records(rows), total


async def find_by_id(conn: asyncpg.Connection, site_id: int) -> Site | None:
    return Site.from_optional(await conn.fetchrow(SITE_SELECT + " WHERE s.id = $1", site_id))


async def insert(conn: asyncpg.Connection, d: dict[str, Any]) -> int:
    return await conn.fetchval(
        """INSERT INTO sites (area_id, code, name, site_type, prefecture, address, latitude, longitude)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING id""",
        d["area_id"], d["code"], d["name"], d["site_type"], d["prefecture"], d["address"], d["latitude"], d["longitude"])


async def update(conn: asyncpg.Connection, site_id: int, fields: dict[str, Any]) -> bool:
    """fields の列だけ更新する（列名は UPDATABLE の許可リストからだけ）。"""
    set_sql, values = build_update_set(fields, UPDATABLE, start=2)
    if not set_sql:
        return await conn.fetchval("SELECT 1 FROM sites WHERE id = $1", site_id) is not None
    return await conn.fetchval(f"UPDATE sites SET {set_sql} WHERE id = $1 RETURNING id", site_id, *values) is not None


async def delete(conn: asyncpg.Connection, site_id: int) -> bool:
    """ノードが残っていると asyncpg.ForeignKeyViolationError。"""
    return await conn.execute("DELETE FROM sites WHERE id = $1", site_id) == "DELETE 1"
