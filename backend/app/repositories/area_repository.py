"""エリアの SQL。"""
import asyncpg

from app.models.facility import Area

# 件数は相関サブクエリで一緒に取る（画面で「局舎 6 / ノード 23」と出すため）
AREA_SELECT = """
    SELECT a.id, a.code, a.name, a.created_at,
           (SELECT COUNT(*) FROM sites s WHERE s.area_id = a.id) AS site_count,
           (SELECT COUNT(*) FROM nodes n JOIN sites s ON s.id = n.site_id WHERE s.area_id = a.id) AS node_count
    FROM areas a
"""


async def list_all(conn: asyncpg.Connection) -> list[Area]:
    return Area.from_records(await conn.fetch(AREA_SELECT + " ORDER BY a.id"))


async def find_by_id(conn: asyncpg.Connection, area_id: int) -> Area | None:
    return Area.from_optional(await conn.fetchrow(AREA_SELECT + " WHERE a.id = $1", area_id))


async def insert(conn: asyncpg.Connection, code: str, name: str) -> int:
    return await conn.fetchval("INSERT INTO areas (code, name) VALUES ($1, $2) RETURNING id", code, name)


async def update_name(conn: asyncpg.Connection, area_id: int, name: str) -> bool:
    return await conn.fetchval("UPDATE areas SET name = $2 WHERE id = $1 RETURNING id", area_id, name) is not None


async def delete(conn: asyncpg.Connection, area_id: int) -> bool:
    """局舎が残っていると外部キー（ON DELETE RESTRICT）で asyncpg.ForeignKeyViolationError になる。"""
    return await conn.execute("DELETE FROM areas WHERE id = $1", area_id) == "DELETE 1"


async def exists(conn: asyncpg.Connection, area_id: int) -> bool:
    return bool(await conn.fetchval("SELECT 1 FROM areas WHERE id = $1", area_id))
