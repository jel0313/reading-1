"""ダッシュボードの集計。画面は 15 秒ごとにこれを 1 回呼ぶだけで、トップ画面の全情報がそろう。"""
import asyncpg

from app.models.dashboard import Dashboard
from app.repositories import dashboard_repository

SEVERITIES = ("critical", "major", "minor", "warning")
STATES = ("up", "degraded", "down", "unreachable")


async def summary(conn: asyncpg.Connection, area_id: int | None) -> Dashboard:
    alarms = {s: {"actionable": 0, "unacked": 0, "masked": 0, "suppressed": 0} for s in SEVERITIES}
    for r in await dashboard_repository.alarm_counts(conn, area_id):
        alarms[r["severity"]] = {k: r[k] for k in ("actionable", "unacked", "masked", "suppressed")}

    by_state = dict.fromkeys(STATES, 0)
    by_layer: dict[str, dict[str, int]] = {}
    for r in await dashboard_repository.node_states(conn, area_id):
        by_state[r["oper_state"]] += r["n"]
        by_layer.setdefault(r["layer"], dict.fromkeys(STATES, 0))[r["oper_state"]] = r["n"]

    return Dashboard(
        alarms=alarms,
        nodes={"by_state": by_state, "by_layer": by_layer, "total": sum(by_state.values())},
        links=await dashboard_repository.link_states(conn, area_id),
        alarms_per_hour=await dashboard_repository.alarms_per_hour(conn),
        top_links=await dashboard_repository.top_links(conn, area_id),
        active_masks=await dashboard_repository.active_mask_count(conn),
        last_sample_at=await dashboard_repository.last_sample_at(conn),   # 古ければ収集系の障害
    )
