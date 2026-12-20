"""ダッシュボード用の集計 SQL。"""
from datetime import datetime

import asyncpg


async def alarm_counts(conn: asyncpg.Connection, area_id: int | None) -> list[dict]:
    """
    発生中アラームを「対応が必要(actionable) / マスク中 / 抑止中」に分けて、重要度別に数える。
    COUNT(*) FILTER (WHERE ...) で、1 回の集計から条件の違う件数をまとめて出す。
    """
    rows = await conn.fetch(
        """
        WITH a AS (
            SELECT al.severity, al.suppressed_by IS NOT NULL AS suppressed, al.acknowledged_at IS NULL AS unacked,
                   matching_mask(al.node_id, al.link_id, al.alarm_type, al.severity, now()) IS NOT NULL AS masked
            FROM alarms al
            LEFT JOIN links l ON l.id = al.link_id
            JOIN nodes n ON n.id = COALESCE(al.node_id, l.a_node_id) JOIN sites s ON s.id = n.site_id
            WHERE al.state = 'active' AND ($1::bigint IS NULL OR s.area_id = $1)
        )
        SELECT severity,
               COUNT(*) FILTER (WHERE NOT masked AND NOT suppressed) AS actionable,
               COUNT(*) FILTER (WHERE NOT masked AND NOT suppressed AND unacked) AS unacked,
               COUNT(*) FILTER (WHERE masked) AS masked,
               COUNT(*) FILTER (WHERE suppressed AND NOT masked) AS suppressed
        FROM a GROUP BY severity
        """, area_id)
    return [dict(r) for r in rows]


async def node_states(conn: asyncpg.Connection, area_id: int | None) -> list[dict]:
    """[{layer, oper_state, n（台数）}]。"""
    rows = await conn.fetch(
        """SELECT n.layer, ns.oper_state, COUNT(*) AS n FROM nodes n JOIN node_status ns ON ns.node_id = n.id
           JOIN sites s ON s.id = n.site_id WHERE ($1::bigint IS NULL OR s.area_id = $1) GROUP BY 1, 2""", area_id)
    return [dict(r) for r in rows]


async def link_states(conn: asyncpg.Connection, area_id: int | None) -> dict[str, int]:
    rows = await conn.fetch(
        """SELECT ls.oper_state, COUNT(*) AS n FROM links l JOIN link_status ls ON ls.link_id = l.id
           JOIN nodes n ON n.id = l.a_node_id JOIN sites s ON s.id = n.site_id
           WHERE ($1::bigint IS NULL OR s.area_id = $1) GROUP BY 1""", area_id)
    return {r["oper_state"]: r["n"] for r in rows}


async def alarms_per_hour(conn: asyncpg.Connection) -> list[dict]:
    """直近 24 時間の 1 時間ごとの発生件数（generate_series で 0 件の時間帯も出す）。"""
    rows = await conn.fetch(
        """
        SELECT h AS hour, COUNT(al.id) AS raised,
               COUNT(al.id) FILTER (WHERE al.severity IN ('critical', 'major')) AS major_or_above
        FROM generate_series(date_trunc('hour', now()) - interval '23 hours', date_trunc('hour', now()), interval '1 hour') AS h
        LEFT JOIN alarms al ON date_trunc('hour', al.first_seen_at) = h
        GROUP BY h ORDER BY h
        """)
    return [dict(r) for r in rows]


async def top_links(conn: asyncpg.Connection, area_id: int | None) -> list[dict]:
    rows = await conn.fetch(
        """SELECT l.id AS link_id, l.name, l.link_type,
                  ROUND(AVG(GREATEST(t.in_bps, t.out_bps)) * 100.0 / (l.capacity_mbps * 1000000.0), 1)::float AS utilization_pct
           FROM traffic_samples t JOIN links l ON l.id = t.link_id
           JOIN nodes n ON n.id = l.a_node_id JOIN sites s ON s.id = n.site_id
           WHERE t.ts >= now() - interval '15 minutes' AND ($1::bigint IS NULL OR s.area_id = $1)
           GROUP BY l.id ORDER BY utilization_pct DESC LIMIT 5""", area_id)
    return [dict(r) for r in rows]


async def active_mask_count(conn: asyncpg.Connection) -> int:
    return await conn.fetchval("SELECT COUNT(*) FROM masks WHERE cancelled_at IS NULL AND period @> now()")


async def last_sample_at(conn: asyncpg.Connection) -> datetime | None:
    return await conn.fetchval("SELECT MAX(ts) FROM traffic_samples WHERE ts > now() - interval '1 day'")
