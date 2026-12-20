"""
アラームの業務ロジック（参照・オペレーター操作・EMS からの通知）。
発報・復旧の判断そのものは alarm_engine.py にある。
"""

import asyncpg

from app.core.errors import AppError, ErrorCode
from app.core.pagination import decode_cursor, encode_cursor, parse_dt
from app.models.actor import Actor
from app.models.alarm import Alarm, AlarmDetail, AlarmEvent, AlarmFilter, AlarmType, BatchResult, RaiseResult
from app.repositories import alarm_repository
from app.schemas.alarm import AlarmIn, BatchEvent, ClearIn
from app.services import alarm_engine


# ---------------------------------------------------------------- 参照
async def list_types(conn: asyncpg.Connection) -> list[AlarmType]:
    return await alarm_repository.list_types(conn)


async def get_alarm(conn: asyncpg.Connection, alarm_id: int) -> Alarm:
    alarm = await alarm_repository.find_by_id(conn, alarm_id)
    if alarm is None:
        raise AppError(ErrorCode.ALARM_NOT_FOUND)
    return alarm


async def get_detail(conn: asyncpg.Connection, alarm_id: int) -> AlarmDetail:
    """アラーム + 履歴 + 根本原因 + このアラームが原因の派生アラーム。"""
    alarm = await get_alarm(conn, alarm_id)
    return AlarmDetail(
        **vars(alarm),
        events=await alarm_repository.list_events(conn, alarm_id),
        root_cause=await alarm_repository.find_by_id(conn, alarm.suppressed_by) if alarm.suppressed_by else None,
        children=await alarm_repository.list_children(conn, alarm_id),
    )


async def list_alarms(conn: asyncpg.Connection, f: AlarmFilter, *, sort: str, cursor: str | None,
                      limit: int) -> tuple[list[Alarm], str | None]:
    """
    カーソル方式のページング。(この 1 ページ, 次のページのカーソル) を返す。
    並び順「severity」= 重要度の高い順 → 新しい順。カーソルは (重要度, 最終検知時刻, id) の 3 つの値。
    1 件多く取って、取れたら「次がある」と判断する。
    """
    by_severity = sort == "severity"
    c = decode_cursor(cursor, {"r", "t", "id"})
    after = (int(c["r"]), parse_dt(c["t"]), int(c["id"])) if c else None
    rows = await alarm_repository.list_page(conn, f, by_severity=by_severity, after=after, limit=limit + 1)
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = encode_cursor({"r": last.sev_rank if by_severity else 0, "t": last.last_seen_at, "id": last.id})
    return rows[:limit], next_cursor


async def list_for_export(conn: asyncpg.Connection, f: AlarmFilter) -> list[Alarm]:
    return await alarm_repository.list_for_export(conn, f)


# ---------------------------------------------------------------- EMS・オペレーターからの発報・復旧
def _origin(actor: Actor) -> str:
    return "ems" if actor.kind == "api_key" else "manual"


async def raise_alarm(conn: asyncpg.Connection, actor: Actor, data: AlarmIn) -> RaiseResult:
    node_id, link_id = await alarm_engine.resolve_source(conn, node_id=data.node_id, hostname=data.hostname,
                                                         link_id=data.link_id, link_name=data.link_name)
    async with conn.transaction():
        return await alarm_engine.raise_alarm(
            conn, node_id=node_id, link_id=link_id, alarm_type=data.alarm_type, severity=data.severity,
            message=data.message, origin=_origin(actor), observed_at=data.observed_at, actor_id=actor.user_id)


async def clear_by_source(conn: asyncpg.Connection, actor: Actor, data: ClearIn) -> int:
    node_id, link_id = await alarm_engine.resolve_source(conn, node_id=data.node_id, hostname=data.hostname,
                                                         link_id=data.link_id, link_name=data.link_name)
    async with conn.transaction():
        alarm_id = await alarm_engine.clear_by_source(conn, node_id=node_id, link_id=link_id, alarm_type=data.alarm_type,
                                                      actor_id=actor.user_id, note=data.note, cleared_at=data.observed_at)
    if alarm_id is None:
        raise AppError(ErrorCode.ALARM_NOT_FOUND, "この設備・種別で発生中のアラームはありません。")
    return alarm_id


async def _batch_one(conn: asyncpg.Connection, ev: BatchEvent) -> dict:
    node_id, link_id = await alarm_engine.resolve_source(conn, node_id=ev.node_id, hostname=ev.hostname,
                                                         link_id=ev.link_id, link_name=ev.link_name)
    if ev.action == "raise":
        r = await alarm_engine.raise_alarm(conn, node_id=node_id, link_id=link_id, alarm_type=ev.alarm_type,
                                           severity=ev.severity, message=ev.message, origin="ems",
                                           observed_at=ev.observed_at, actor_id=None)
        return {"status": 201 if r.is_new else 200, "alarm_id": r.alarm_id}
    aid = await alarm_engine.clear_by_source(conn, node_id=node_id, link_id=link_id, alarm_type=ev.alarm_type,
                                             actor_id=None, cleared_at=ev.observed_at)
    return {"status": 200 if aid else 404, "alarm_id": aid}


async def batch(conn: asyncpg.Connection, events: list[BatchEvent]) -> BatchResult:
    """EMS がまとめて送る用。1 件ごとに SAVEPOINT を切り、失敗した 1 件だけを取り消す。"""
    results: list[dict] = []
    for idx, ev in enumerate(events):
        try:
            async with conn.transaction():
                results.append({"index": idx, **await _batch_one(conn, ev)})
        except AppError as e:
            results.append({"index": idx, "status": e.status_code, "error": {"code": e.code.value, "message": e.message}})
    failed = sum(1 for r in results if r["status"] >= 400)
    return BatchResult(processed=len(results) - failed, failed=failed, results=results)


# ---------------------------------------------------------------- オペレーター操作
async def acknowledge(conn: asyncpg.Connection, actor: Actor, alarm_id: int) -> Alarm:
    """確認（ACK）= 「担当者が把握した」という印。障害そのものは直っていないので state は active のまま。"""
    await get_alarm(conn, alarm_id)
    if await alarm_repository.acknowledge(conn, alarm_id, actor.id):
        await alarm_repository.add_event(conn, alarm_id, "acknowledged", actor.id)
    return await get_alarm(conn, alarm_id)


async def unacknowledge(conn: asyncpg.Connection, actor: Actor, alarm_id: int) -> Alarm:
    await get_alarm(conn, alarm_id)
    if await alarm_repository.unacknowledge(conn, alarm_id):
        await alarm_repository.add_event(conn, alarm_id, "unacknowledged", actor.id)
    return await get_alarm(conn, alarm_id)


async def acknowledge_many(conn: asyncpg.Connection, actor: Actor, alarm_ids: list[int]) -> int:
    async with conn.transaction():
        done = await alarm_repository.acknowledge_many(conn, alarm_ids, actor.id)
        await alarm_repository.add_events(conn, done, "acknowledged", actor.id)
    return len(done)


async def manual_clear(conn: asyncpg.Connection, actor: Actor, alarm_id: int, note: str) -> Alarm:
    """手動復旧（装置からの復旧通知が来ない場合など）。"""
    async with conn.transaction():
        await alarm_engine.clear_alarm(conn, alarm_id, actor_id=actor.id, note=note or "手動復旧")
    return await get_alarm(conn, alarm_id)


async def add_comment(conn: asyncpg.Connection, actor: Actor, alarm_id: int, note: str) -> AlarmEvent:
    await get_alarm(conn, alarm_id)
    return await alarm_repository.add_comment(conn, alarm_id, actor.id, note)


