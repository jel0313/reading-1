"""
監視ダッシュボード API。画面は 15 秒ごとにこの 1 本を呼ぶだけで、トップ画面の全情報がそろう。
（画面の部品ごとに API を分けると、毎回 6〜7 往復のリクエストになる）
"""
from typing import Annotated, Any

from fastapi import APIRouter, Query

from app.api.deps import Conn, Reader

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard")
async def dashboard(_: Reader, conn: Conn, area_id: Annotated[int | None, Query(ge=1)] = None) -> dict[str, Any]:
    # 発生中アラームを「対応が必要(actionable) / マスク中 / 抑止中」に分けて、重要度別に数える
    alarms = await conn.fetch(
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
    sev = {s: {"actionable": 0, "unacked": 0, "masked": 0, "suppressed": 0} for s in ("critical", "major", "minor", "warning")}
    for r in alarms:
        sev[r["severity"]] = {k: r[k] for k in ("actionable", "unacked", "masked", "suppressed")}

    node_states = await conn.fetch(
        """SELECT n.layer, ns.oper_state, COUNT(*) AS n FROM nodes n JOIN node_status ns ON ns.node_id = n.id
           JOIN sites s ON s.id = n.site_id WHERE ($1::bigint IS NULL OR s.area_id = $1) GROUP BY 1, 2""", area_id)
    by_state = {"up": 0, "degraded": 0, "down": 0, "unreachable": 0}
    by_layer: dict[str, dict[str, int]] = {}
    for r in node_states:
        by_state[r["oper_state"]] += r["n"]
        by_layer.setdefault(r["layer"], {"up": 0, "degraded": 0, "down": 0, "unreachable": 0})[r["oper_state"]] = r["n"]

    link_states = await conn.fetch(
        """SELECT ls.oper_state, COUNT(*) AS n FROM links l JOIN link_status ls ON ls.link_id = l.id
           JOIN nodes n ON n.id = l.a_node_id JOIN sites s ON s.id = n.site_id
           WHERE ($1::bigint IS NULL OR s.area_id = $1) GROUP BY 1""", area_id)

    # 直近 24 時間の 1 時間ごとの発生件数（generate_series で 0 件の時間帯も出す）
    hourly = await conn.fetch(
        """
        SELECT h AS hour, COUNT(al.id) AS raised,
               COUNT(al.id) FILTER (WHERE al.severity IN ('critical', 'major')) AS major_or_above
        FROM generate_series(date_trunc('hour', now()) - interval '23 hours', date_trunc('hour', now()), interval '1 hour') AS h
        LEFT JOIN alarms al ON date_trunc('hour', al.first_seen_at) = h
        GROUP BY h ORDER BY h
        """)
    top_links = await conn.fetch(
        """SELECT l.id AS link_id, l.name, l.link_type,
                  ROUND(AVG(GREATEST(t.in_bps, t.out_bps)) * 100.0 / (l.capacity_mbps * 1000000.0), 1)::float AS utilization_pct
           FROM traffic_samples t JOIN links l ON l.id = t.link_id
           JOIN nodes n ON n.id = l.a_node_id JOIN sites s ON s.id = n.site_id
           WHERE t.ts >= now() - interval '15 minutes' AND ($1::bigint IS NULL OR s.area_id = $1)
           GROUP BY l.id ORDER BY utilization_pct DESC LIMIT 5""", area_id)
    masks = await conn.fetchval("SELECT COUNT(*) FROM masks WHERE cancelled_at IS NULL AND period @> now()")
    last_sample = await conn.fetchval("SELECT MAX(ts) FROM traffic_samples WHERE ts > now() - interval '1 day'")
    return {
        "alarms": sev,
        "nodes": {"by_state": by_state, "by_layer": by_layer, "total": sum(by_state.values())},
        "links": {r["oper_state"]: r["n"] for r in link_states},
        "alarms_per_hour": [dict(r) for r in hourly],
        "top_links": [dict(r) for r in top_links],
        "active_masks": masks,
        "last_sample_at": last_sample,   # 収集が止まっていないかの確認用（古ければ収集系の障害）
    }
