"""障害マスクの SQL。"""
from datetime import datetime

import asyncpg

from app.models.mask import Mask, MaskedAlarm

# 状態（予定・有効・終了・取消）と「今隠しているアラーム数」は保存せず毎回計算する
MASK_SELECT = """
    SELECT m.*, u.display_name AS created_by_name,
           CASE m.scope_type
               WHEN 'area' THEN (SELECT code || ' ' || name FROM areas WHERE id = m.scope_id)
               WHEN 'site' THEN (SELECT code || ' ' || name FROM sites WHERE id = m.scope_id)
               WHEN 'node' THEN (SELECT hostname FROM nodes WHERE id = m.scope_id)
               ELSE (SELECT name FROM links WHERE id = m.scope_id) END AS scope_name,
           CASE WHEN m.cancelled_at IS NOT NULL THEN 'cancelled'
                WHEN now() < m.starts_at THEN 'scheduled'
                WHEN now() >= m.ends_at THEN 'ended'
                ELSE 'active' END AS status,
           (SELECT COUNT(*) FROM alarms a WHERE a.state = 'active'
              AND matching_mask(a.node_id, a.link_id, a.alarm_type, a.severity, now()) = m.id) AS masked_alarm_count
    FROM masks m LEFT JOIN users u ON u.id = m.created_by
"""
SCOPE_TABLE = {"area": "areas", "site": "sites", "node": "nodes", "link": "links"}


async def find_by_id(conn: asyncpg.Connection, mask_id: int) -> Mask | None:
    return Mask.from_optional(await conn.fetchrow(f"SELECT * FROM ({MASK_SELECT}) x WHERE x.id = $1", mask_id))


async def list_by_status(conn: asyncpg.Connection, status: str, limit: int) -> list[Mask]:
    """status=current は「有効 + 予定」、all はすべて。"""
    cond = {"current": "x.status IN ('active', 'scheduled')", "all": "TRUE"}.get(status, "x.status = $2")
    params = [limit] if status in ("current", "all") else [limit, status]
    return Mask.from_records(await conn.fetch(
        f"SELECT * FROM ({MASK_SELECT}) x WHERE {cond} ORDER BY x.starts_at DESC LIMIT $1", *params))


async def scope_exists(conn: asyncpg.Connection, scope_type: str, scope_id: int) -> bool:
    # テーブル名はプレースホルダにできない。許可リスト(SCOPE_TABLE)から選ぶので、文字列に埋め込んでも安全
    return bool(await conn.fetchval(f"SELECT 1 FROM {SCOPE_TABLE[scope_type]} WHERE id = $1", scope_id))


async def insert(conn: asyncpg.Connection, *, name: str, scope_type: str, scope_id: int, alarm_types: list[str] | None,
                 severities: list[str] | None, starts_at: datetime | None, ends_at: datetime, reason: str,
                 ticket_no: str | None, created_by: int) -> int:
    return await conn.fetchval(
        """INSERT INTO masks (name, scope_type, scope_id, alarm_types, severities, starts_at, ends_at, reason, ticket_no, created_by)
           VALUES ($1, $2, $3, $4, $5, COALESCE($6, now()), $7, $8, $9, $10) RETURNING id""",
        name, scope_type, scope_id, alarm_types, severities, starts_at, ends_at, reason, ticket_no, created_by)


async def update(conn: asyncpg.Connection, mask_id: int, *, ends_at: datetime | None, reason: str | None) -> None:
    await conn.execute("UPDATE masks SET ends_at = COALESCE($2, ends_at), reason = COALESCE($3, reason) WHERE id = $1",
                       mask_id, ends_at, reason)


async def cancel(conn: asyncpg.Connection, mask_id: int) -> bool:
    """まだ終わっていないマスクだけ取り消せる。"""
    return await conn.fetchval(
        "UPDATE masks SET cancelled_at = now() WHERE id = $1 AND cancelled_at IS NULL AND ends_at > now() RETURNING id",
        mask_id) is not None


# ---------------------------------------------------------------- プレビュー用の集計
async def list_matching_alarms(conn: asyncpg.Connection, mask_id: int, at: datetime) -> list[MaskedAlarm]:
    """このマスクが時刻 at に隠す、発生中のアラーム。判定は本番と同じ matching_mask() 関数。"""
    return MaskedAlarm.from_records(await conn.fetch(
        """SELECT a.id, a.alarm_type, a.severity, COALESCE(n.hostname, l.name) AS source_name
           FROM alarms a LEFT JOIN nodes n ON n.id = a.node_id LEFT JOIN links l ON l.id = a.link_id
           WHERE a.state = 'active' AND matching_mask(a.node_id, a.link_id, a.alarm_type, a.severity, $2) = $1
           ORDER BY severity_rank(a.severity) DESC, a.id""",
        mask_id, at))


async def count_nodes_in_scope(conn: asyncpg.Connection, scope_type: str, scope_id: int) -> int:
    return await conn.fetchval(
        """SELECT COUNT(*) FROM nodes n JOIN sites s ON s.id = n.site_id
           WHERE ($1 = 'area' AND s.area_id = $2) OR ($1 = 'site' AND s.id = $2) OR ($1 = 'node' AND n.id = $2)
              OR ($1 = 'link' AND n.id IN (SELECT a_node_id FROM links WHERE id = $2 UNION SELECT z_node_id FROM links WHERE id = $2))""",
        scope_type, scope_id)


async def count_links_in_scope(conn: asyncpg.Connection, scope_type: str, scope_id: int) -> int:
    return await conn.fetchval(
        """SELECT COUNT(*) FROM links l WHERE ($1 = 'link' AND l.id = $2) OR ($1 <> 'link' AND EXISTS (
               SELECT 1 FROM nodes n JOIN sites s ON s.id = n.site_id WHERE n.id IN (l.a_node_id, l.z_node_id)
               AND (($1 = 'area' AND s.area_id = $2) OR ($1 = 'site' AND s.id = $2) OR ($1 = 'node' AND n.id = $2))))""",
        scope_type, scope_id)
