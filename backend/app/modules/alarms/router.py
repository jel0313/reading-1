"""
アラーム API。

  POST /alarms           発生（EMS・オペレーター）       201 新規 / 200 重複（回数を +1）
  POST /alarms/clear     設備＋種別で復旧（EMS）         200 / 404（発生中のものがない）
  POST /alarms/batch     まとめて送る（EMS）             207（1 件ごとの結果）
  GET  /alarms           一覧（既定: 発生中・マスクなし・抑止なし = オペレーターが対応すべきもの）
  GET  /alarms/{id}      詳細（履歴・根本原因・派生アラーム）
  POST /alarms/{id}/ack | /unack | /clear | /comments
  POST /alarms/ack       一括確認
  GET  /alarms/export.csv
"""
import csv
import io
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, model_validator

from app.api.deps import Actor, AnyActor, Conn, Operator, Reader
from app.api.pagination import decode_cursor, encode_cursor, parse_dt
from app.api.schemas import CursorPage, InputModel, errors
from app.api.sql import Where
from app.core.errors import AppError, ErrorCode
from app.core.permissions import Perm
from app.modules.alarms import engine

router = APIRouter(tags=["alarms"])
Id = Annotated[int, Path(ge=1)]
Severity = Literal["critical", "major", "minor", "warning"]


async def alarm_writer(actor: AnyActor) -> Actor:
    """EMS（API キー: alarm:ingest）とオペレーター（alarm:operate）の両方が発報できる。"""
    if not (actor.can(Perm.ALARM_INGEST) or actor.can(Perm.ALARM_OPERATE)):
        raise AppError(ErrorCode.PERMISSION_DENIED, details=[{"required_permission": "alarm:ingest or alarm:operate"}])
    return actor


AlarmWriter = Annotated[Actor, Depends(alarm_writer)]


# ---------------------------------------------------------------- スキーマ
class SourceIn(InputModel):
    """対象設備。ID か名前のどちらかで指定する。"""
    node_id: int | None = Field(default=None, ge=1)
    hostname: str | None = Field(default=None, max_length=30)
    link_id: int | None = Field(default=None, ge=1)
    link_name: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def one_source(self) -> "SourceIn":
        node = self.node_id is not None or self.hostname is not None
        link = self.link_id is not None or self.link_name is not None
        if node == link:
            raise ValueError("ノード（node_id / hostname）かリンク（link_id / link_name）のどちらか一方を指定してください。")
        return self


class AlarmIn(SourceIn):
    alarm_type: str = Field(pattern=r"^[A-Z_]{3,40}$", examples=["LINK_DOWN"])
    severity: Severity | None = Field(default=None, description="省略時は種別ごとの既定値")
    message: str = Field(default="", max_length=500)
    observed_at: datetime | None = Field(default=None, description="装置側で検知した時刻（省略時は受信時刻）")


class ClearIn(SourceIn):
    alarm_type: str = Field(pattern=r"^[A-Z_]{3,40}$")
    observed_at: datetime | None = None
    note: str = Field(default="", max_length=500)


class BatchEvent(AlarmIn):
    action: Literal["raise", "clear"] = "raise"


class BatchIn(InputModel):
    events: list[BatchEvent] = Field(min_length=1, max_length=1000)


class NoteIn(InputModel):
    note: str = Field(default="", max_length=1000)


class CommentIn(InputModel):
    note: str = Field(min_length=1, max_length=1000)


class BulkAckIn(InputModel):
    ids: list[int] = Field(min_length=1, max_length=500)


class AlarmOut(BaseModel):
    id: int
    node_id: int | None
    link_id: int | None
    source_type: Literal["node", "link"]
    source_name: str
    site_code: str
    area_code: str
    alarm_type: str
    type_description: str
    is_root_cause: bool
    severity: Severity
    state: Literal["active", "cleared"]
    message: str
    origin: str
    first_seen_at: datetime
    last_seen_at: datetime
    occurrence_count: int
    cleared_at: datetime | None
    acknowledged_at: datetime | None
    acknowledged_by_name: str | None
    masked: bool                     # 今この瞬間、障害マスクにかかっているか
    active_mask_id: int | None
    suppressed_by: int | None        # 根本原因アラームの ID
    child_count: int                 # このアラームが抑止している派生アラームの数


class AlarmEventOut(BaseModel):
    event: str
    actor_name: str | None
    note: str
    created_at: datetime


class AlarmDetail(AlarmOut):
    events: list[AlarmEventOut]
    root_cause: AlarmOut | None
    children: list[AlarmOut]


class AlarmTypeOut(BaseModel):
    code: str
    description: str
    source_type: str
    default_severity: str
    is_root_cause: bool


# ---------------------------------------------------------------- SQL
# 一覧・詳細で共通の SELECT。masked は「今」有効なマスクがあるかを毎回計算する（期限切れは自動で外れる）
ALARM_SELECT = """
    SELECT a.id, a.node_id, a.link_id, CASE WHEN a.node_id IS NULL THEN 'link' ELSE 'node' END AS source_type,
           COALESCE(n.hostname, l.name) AS source_name, s.code AS site_code, ar.code AS area_code, s.area_id, s.id AS site_id,
           a.alarm_type, t.description AS type_description, t.is_root_cause, a.severity, a.state, a.message, a.origin,
           a.first_seen_at, a.last_seen_at, a.occurrence_count, a.cleared_at, a.acknowledged_at,
           u.display_name AS acknowledged_by_name, a.suppressed_by,
           m.mask_id AS active_mask_id, (m.mask_id IS NOT NULL) AS masked,
           (SELECT COUNT(*) FROM alarms c WHERE c.suppressed_by = a.id AND c.state = 'active') AS child_count,
           severity_rank(a.severity) AS sev_rank
    FROM alarms a
    JOIN alarm_types t ON t.code = a.alarm_type
    LEFT JOIN nodes n ON n.id = a.node_id
    LEFT JOIN links l ON l.id = a.link_id
    JOIN nodes src ON src.id = COALESCE(a.node_id, l.a_node_id)      -- リンクは下流側ノードの局舎で表示
    JOIN sites s ON s.id = src.site_id
    JOIN areas ar ON ar.id = s.area_id
    LEFT JOIN users u ON u.id = a.acknowledged_by
    CROSS JOIN LATERAL (SELECT matching_mask(a.node_id, a.link_id, a.alarm_type, a.severity, now()) AS mask_id) m
"""


async def _get(conn, alarm_id: int) -> dict:
    row = await conn.fetchrow(f"SELECT * FROM ({ALARM_SELECT}) x WHERE x.id = $1", alarm_id)
    if row is None:
        raise AppError(ErrorCode.ALARM_NOT_FOUND)
    return dict(row)


def _filters(*, state: str | None, min_severity: str | None, alarm_type: str | None, source_type: str | None,
             node_id: int | None, link_id: int | None, area_id: int | None, site_id: int | None, origin: str | None,
             include_masked: bool, include_suppressed: bool, unacked_only: bool, since: datetime | None,
             q: str | None) -> Where:
    w = Where()
    if state:
        w.add("x.state = {}", state)
    if min_severity:
        w.add("x.sev_rank >= severity_rank({})", min_severity)
    if alarm_type:
        w.add("x.alarm_type = {}", alarm_type)
    if source_type:
        w.add("x.source_type = {}", source_type)
    if node_id:
        w.add("x.node_id = {}", node_id)
    if link_id:
        w.add("x.link_id = {}", link_id)
    if area_id:
        w.add("x.area_id = {}", area_id)
    if site_id:
        w.add("x.site_id = {}", site_id)
    if origin:
        w.add("x.origin = {}", origin)
    if not include_masked:
        w.add("NOT x.masked")
    if not include_suppressed:
        w.add("x.suppressed_by IS NULL")
    if unacked_only:
        w.add("x.acknowledged_at IS NULL")
    if since:
        w.add("x.first_seen_at >= {}", since)
    if q:
        w.add("x.source_name ILIKE {}", f"%{q}%")
    return w


class AlarmQuery:
    """一覧と CSV 出力で同じ検索条件を使うため、クエリパラメータをクラスにまとめる（依存性注入で受け取る）。"""

    def __init__(
        self,
        state: Literal["active", "cleared"] | None = "active",
        min_severity: Severity | None = None,
        alarm_type: Annotated[str | None, Query(max_length=40)] = None,
        source_type: Literal["node", "link"] | None = None,
        node_id: Annotated[int | None, Query(ge=1)] = None,
        link_id: Annotated[int | None, Query(ge=1)] = None,
        area_id: Annotated[int | None, Query(ge=1)] = None,
        site_id: Annotated[int | None, Query(ge=1)] = None,
        origin: Literal["ems", "threshold", "manual"] | None = None,
        include_masked: bool = False,
        include_suppressed: bool = False,
        unacked_only: bool = False,
        since: datetime | None = None,
        q: Annotated[str | None, Query(max_length=60)] = None,
    ) -> None:
        self.where = _filters(state=state, min_severity=min_severity, alarm_type=alarm_type, source_type=source_type,
                              node_id=node_id, link_id=link_id, area_id=area_id, site_id=site_id, origin=origin,
                              include_masked=include_masked, include_suppressed=include_suppressed,
                              unacked_only=unacked_only, since=since, q=q)


# ---------------------------------------------------------------- 発生・復旧
@router.get("/alarm-types", response_model=list[AlarmTypeOut])
async def alarm_types(_: Reader, conn: Conn):
    return [dict(r) for r in await conn.fetch("SELECT * FROM alarm_types ORDER BY source_type, code")]


@router.post("/alarms", response_model=AlarmOut, status_code=201,
             responses={200: {"description": "既存の発生中アラームに集約された（重複）"}, **errors(404, 422)})
async def raise_alarm(data: AlarmIn, actor: AlarmWriter, conn: Conn, response: Response):
    node_id, link_id = await engine.resolve_source(conn, node_id=data.node_id, hostname=data.hostname,
                                                   link_id=data.link_id, link_name=data.link_name)
    async with conn.transaction():
        alarm_id, is_new = await engine.raise_alarm(
            conn, node_id=node_id, link_id=link_id, alarm_type=data.alarm_type, severity=data.severity,
            message=data.message, origin="ems" if actor.kind == "api_key" else "manual",
            observed_at=data.observed_at, actor_id=actor.id if actor.kind == "user" else None)
    # 新規なら 201 + Location、既存に集約されたなら 200（同じリクエストを何度送っても行が増えない＝冪等）
    if is_new:
        response.headers["Location"] = f"/api/v1/alarms/{alarm_id}"
    else:
        response.status_code = 200
    return await _get(conn, alarm_id)


@router.post("/alarms/clear", response_model=AlarmOut, responses=errors(404, 422))
async def clear_by_source(data: ClearIn, actor: AlarmWriter, conn: Conn):
    node_id, link_id = await engine.resolve_source(conn, node_id=data.node_id, hostname=data.hostname,
                                                   link_id=data.link_id, link_name=data.link_name)
    async with conn.transaction():
        alarm_id = await engine.clear_by_source(conn, node_id=node_id, link_id=link_id, alarm_type=data.alarm_type,
                                                actor_id=actor.id if actor.kind == "user" else None, note=data.note,
                                                cleared_at=data.observed_at)
    if alarm_id is None:
        raise AppError(ErrorCode.ALARM_NOT_FOUND, "この設備・種別で発生中のアラームはありません。")
    return await _get(conn, alarm_id)


@router.post("/alarms/batch", status_code=207, responses=errors(422))
async def batch(data: BatchIn, actor: AlarmWriter, conn: Conn) -> JSONResponse:
    """EMS がまとめて送る用。1 件ごとに SAVEPOINT を切り、失敗した 1 件だけを取り消す。"""
    results: list[dict[str, Any]] = []
    for idx, ev in enumerate(data.events):
        try:
            async with conn.transaction():
                node_id, link_id = await engine.resolve_source(conn, node_id=ev.node_id, hostname=ev.hostname,
                                                               link_id=ev.link_id, link_name=ev.link_name)
                if ev.action == "raise":
                    aid, new = await engine.raise_alarm(conn, node_id=node_id, link_id=link_id, alarm_type=ev.alarm_type,
                                                        severity=ev.severity, message=ev.message, origin="ems",
                                                        observed_at=ev.observed_at, actor_id=None)
                    results.append({"index": idx, "status": 201 if new else 200, "alarm_id": aid})
                else:
                    aid = await engine.clear_by_source(conn, node_id=node_id, link_id=link_id, alarm_type=ev.alarm_type,
                                                       actor_id=None, cleared_at=ev.observed_at)
                    results.append({"index": idx, "status": 200 if aid else 404, "alarm_id": aid})
        except AppError as e:
            results.append({"index": idx, "status": e.status_code, "error": {"code": e.code.value, "message": e.message}})
    failed = sum(1 for r in results if r["status"] >= 400)
    return JSONResponse({"processed": len(results) - failed, "failed": failed, "results": results},
                        status_code=200 if failed == 0 else 207)


# ---------------------------------------------------------------- 参照
@router.get("/alarms", response_model=CursorPage[AlarmOut], responses=errors(400))
async def list_alarms(
    _: Reader, conn: Conn, query: Annotated[AlarmQuery, Depends()],
    sort: Literal["severity", "-last_seen"] = "severity",
    cursor: Annotated[str | None, Query(max_length=300)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """
    並び順「severity」= 重要度の高い順 → 新しい順。カーソルは (重要度, 最終検知時刻, id) の 3 つの値。
    """
    w = query.where
    rank = "x.sev_rank" if sort == "severity" else "0"
    c = decode_cursor(cursor, {"r", "t", "id"})
    if c:
        w.add(f"({rank}, x.last_seen_at, x.id) < ({{}}, {{}}, {{}})", int(c["r"]), parse_dt(c["t"]), int(c["id"]))
    lim = w.param(limit + 1)
    rows = [dict(r) for r in await conn.fetch(
        f"SELECT *, {rank} AS cur_rank FROM ({ALARM_SELECT}) x WHERE {w.sql} "
        f"ORDER BY {rank} DESC, x.last_seen_at DESC, x.id DESC LIMIT {lim}", *w.params)]
    nxt = None
    if len(rows) > limit:
        last = rows[limit - 1]
        nxt = encode_cursor({"r": last["cur_rank"], "t": last["last_seen_at"], "id": last["id"]})
    return CursorPage(items=rows[:limit], next_cursor=nxt)


@router.get("/alarms/export.csv", response_class=StreamingResponse)
async def export_csv(_: Reader, conn: Conn, query: Annotated[AlarmQuery, Depends()]):
    """同じ検索条件で CSV を返す（Content-Type が JSON ではなく text/csv のレスポンスの例）。"""
    w = query.where
    rows = await conn.fetch(f"SELECT * FROM ({ALARM_SELECT}) x WHERE {w.sql} ORDER BY x.first_seen_at DESC LIMIT 10000", *w.params)
    buf = io.StringIO()
    buf.write("\ufeff")  # Excel で文字化けしないよう BOM を付ける
    wr = csv.writer(buf)
    wr.writerow(["id", "severity", "alarm_type", "source", "site", "area", "state", "first_seen_at", "last_seen_at",
                 "count", "acknowledged", "masked", "suppressed_by", "message"])
    for r in rows:
        wr.writerow([r["id"], r["severity"], r["alarm_type"], r["source_name"], r["site_code"], r["area_code"], r["state"],
                     r["first_seen_at"].isoformat(), r["last_seen_at"].isoformat(), r["occurrence_count"],
                     "yes" if r["acknowledged_at"] else "no", "yes" if r["masked"] else "no", r["suppressed_by"] or "", r["message"]])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="alarms.csv"'})


@router.get("/alarms/{alarm_id}", response_model=AlarmDetail, responses=errors(404))
async def get_alarm(alarm_id: Id, _: Reader, conn: Conn):
    alarm = await _get(conn, alarm_id)
    events = await conn.fetch(
        """SELECT e.event, u.display_name AS actor_name, e.note, e.created_at FROM alarm_events e
           LEFT JOIN users u ON u.id = e.actor_id WHERE e.alarm_id = $1 ORDER BY e.created_at, e.id""", alarm_id)
    children = await conn.fetch(f"SELECT * FROM ({ALARM_SELECT}) x WHERE x.suppressed_by = $1 AND x.state = 'active' "
                                "ORDER BY x.sev_rank DESC, x.id LIMIT 100", alarm_id)
    root = await _get(conn, alarm["suppressed_by"]) if alarm["suppressed_by"] else None
    return {**alarm, "events": [dict(e) for e in events], "root_cause": root, "children": [dict(c) for c in children]}


# ---------------------------------------------------------------- オペレーター操作
async def _ack(conn, alarm_id: int, actor: Actor, ack: bool) -> None:
    sql = ("UPDATE alarms SET acknowledged_at = now(), acknowledged_by = $2, version = version + 1 "
           "WHERE id = $1 AND acknowledged_at IS NULL RETURNING id") if ack else \
          ("UPDATE alarms SET acknowledged_at = NULL, acknowledged_by = NULL, version = version + 1 "
           "WHERE id = $1 AND acknowledged_at IS NOT NULL AND $2::bigint IS NOT NULL RETURNING id")
    if await conn.fetchval(sql, alarm_id, actor.id):
        await engine.add_event(conn, alarm_id, "acknowledged" if ack else "unacknowledged", actor.id)


@router.post("/alarms/ack", responses=errors(422))
async def bulk_ack(data: BulkAckIn, actor: Operator, conn: Conn) -> dict[str, int]:
    """確認（ACK）= 「担当者が把握した」という印。障害そのものは直っていないので state は active のまま。"""
    async with conn.transaction():
        rows = await conn.fetch(
            """UPDATE alarms SET acknowledged_at = now(), acknowledged_by = $2, version = version + 1
               WHERE id = ANY($1::bigint[]) AND acknowledged_at IS NULL AND state = 'active' RETURNING id""",
            data.ids, actor.id)
        await conn.executemany("INSERT INTO alarm_events (alarm_id, event, actor_id) VALUES ($1, 'acknowledged', $2)",
                               [(r["id"], actor.id) for r in rows])
    return {"acknowledged": len(rows)}


@router.post("/alarms/{alarm_id}/ack", response_model=AlarmOut, responses=errors(404))
async def ack(alarm_id: Id, actor: Operator, conn: Conn):
    await _get(conn, alarm_id)
    await _ack(conn, alarm_id, actor, True)
    return await _get(conn, alarm_id)


@router.post("/alarms/{alarm_id}/unack", response_model=AlarmOut, responses=errors(404))
async def unack(alarm_id: Id, actor: Operator, conn: Conn):
    await _get(conn, alarm_id)
    await _ack(conn, alarm_id, actor, False)
    return await _get(conn, alarm_id)


@router.post("/alarms/{alarm_id}/clear", response_model=AlarmOut, responses=errors(404, 409))
async def manual_clear(alarm_id: Id, data: NoteIn, actor: Operator, conn: Conn):
    """手動復旧（装置からの復旧通知が来ない場合など）。"""
    async with conn.transaction():
        await engine.clear_alarm(conn, alarm_id, actor_id=actor.id, note=data.note or "手動復旧")
    return await _get(conn, alarm_id)


@router.post("/alarms/{alarm_id}/comments", response_model=AlarmEventOut, status_code=201, responses=errors(404))
async def comment(alarm_id: Id, data: CommentIn, actor: Operator, conn: Conn):
    await _get(conn, alarm_id)
    row = await conn.fetchrow(
        """WITH e AS (INSERT INTO alarm_events (alarm_id, event, actor_id, note) VALUES ($1, 'commented', $2, $3) RETURNING *)
           SELECT e.event, u.display_name AS actor_name, e.note, e.created_at FROM e LEFT JOIN users u ON u.id = e.actor_id""",
        alarm_id, actor.id, data.note)
    return dict(row)
