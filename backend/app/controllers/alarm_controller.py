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
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse

from app.dependencies import AlarmWriter, Conn, Operator, Reader
from app.models.alarm import AlarmFilter
from app.schemas.alarm import (
    AlarmDetail,
    AlarmEventOut,
    AlarmIn,
    AlarmOut,
    AlarmSort,
    AlarmTypeOut,
    BatchIn,
    BulkAckIn,
    ClearIn,
    CommentIn,
    NoteIn,
    Severity,
)
from app.schemas.common import CursorPage, errors
from app.services import alarm_service

router = APIRouter(tags=["alarms"])
Id = Annotated[int, Path(ge=1)]


class AlarmQuery:
    """一覧と CSV 出力で同じ検索条件を使うため、クエリパラメーターをクラスにまとめる（Depends() で受け取る）。"""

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
        self.filter = AlarmFilter(state=state, min_severity=min_severity, alarm_type=alarm_type, source_type=source_type,
                                  node_id=node_id, link_id=link_id, area_id=area_id, site_id=site_id, origin=origin,
                                  include_masked=include_masked, include_suppressed=include_suppressed,
                                  unacked_only=unacked_only, since=since, q=q)


# ---------------------------------------------------------------- 発生・復旧（EMS・オペレーター）
@router.get("/alarm-types", response_model=list[AlarmTypeOut])
async def alarm_types(_: Reader, conn: Conn):
    """アラーム種別の一覧（既定の重要度・ノード用かリンク用か・根本原因になる種別か）。"""
    return await alarm_service.list_types(conn)


@router.post("/alarms", response_model=AlarmOut, status_code=201,
             responses={200: {"description": "既存の発生中アラームに集約された（重複）"}, **errors(404, 422)})
async def raise_alarm(data: AlarmIn, actor: AlarmWriter, conn: Conn, response: Response):
    """アラームを発報する。新規なら 201 + Location、既存に集約されたなら 200（同じものを何度送っても行が増えない）。"""
    result = await alarm_service.raise_alarm(conn, actor, data)
    if result.is_new:
        response.headers["Location"] = f"/api/v1/alarms/{result.alarm_id}"
    else:
        response.status_code = 200
    return await alarm_service.get_alarm(conn, result.alarm_id)


@router.post("/alarms/clear", response_model=AlarmOut, responses=errors(404, 422))
async def clear_by_source(data: ClearIn, actor: AlarmWriter, conn: Conn):
    """設備＋種別で発生中のアラームを復旧させる（EMS からの復旧通知）。"""
    alarm_id = await alarm_service.clear_by_source(conn, actor, data)
    return await alarm_service.get_alarm(conn, alarm_id)


@router.post("/alarms/batch", status_code=207, responses=errors(422))
async def batch(data: BatchIn, _: AlarmWriter, conn: Conn) -> JSONResponse:
    """EMS がまとめて送る用。1 件ごとの結果を返す（全部成功なら 200、失敗があれば 207）。"""
    result = await alarm_service.batch(conn, data.events)
    return JSONResponse(asdict(result), status_code=200 if result.failed == 0 else 207)


# ---------------------------------------------------------------- 参照
@router.get("/alarms", response_model=CursorPage[AlarmOut], responses=errors(400))
async def list_alarms(
    _: Reader, conn: Conn, query: Annotated[AlarmQuery, Depends()],
    sort: AlarmSort = "severity",
    cursor: Annotated[str | None, Query(max_length=300)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """アラームの一覧（カーソル方式のページング）。次のページは next_cursor を cursor に付けて呼ぶ。"""
    items, next_cursor = await alarm_service.list_alarms(conn, query.filter, sort=sort, cursor=cursor, limit=limit)
    return CursorPage(items=items, next_cursor=next_cursor)


@router.get("/alarms/export.csv", response_class=StreamingResponse)
async def export_csv(_: Reader, conn: Conn, query: Annotated[AlarmQuery, Depends()]):
    """同じ検索条件で CSV を返す（Content-Type が JSON ではなく text/csv のレスポンスの例）。"""
    alarms = await alarm_service.list_for_export(conn, query.filter)
    buf = io.StringIO()
    buf.write("\ufeff")  # Excel で文字化けしないよう BOM を付ける
    wr = csv.writer(buf)
    wr.writerow(["id", "severity", "alarm_type", "source", "site", "area", "state", "first_seen_at", "last_seen_at",
                 "count", "acknowledged", "masked", "suppressed_by", "message"])
    for a in alarms:
        wr.writerow([a.id, a.severity, a.alarm_type, a.source_name, a.site_code, a.area_code, a.state,
                     a.first_seen_at.isoformat(), a.last_seen_at.isoformat(), a.occurrence_count,
                     "yes" if a.acknowledged_at else "no", "yes" if a.masked else "no", a.suppressed_by or "", a.message])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": 'attachment; filename="alarms.csv"'})


@router.get("/alarms/{alarm_id}", response_model=AlarmDetail, responses=errors(404))
async def get_alarm(alarm_id: Id, _: Reader, conn: Conn):
    """アラームの詳細（履歴・根本原因・このアラームが原因の派生アラーム）。"""
    return await alarm_service.get_detail(conn, alarm_id)


# ---------------------------------------------------------------- オペレーター操作
@router.post("/alarms/ack", responses=errors(422))
async def bulk_ack(data: BulkAckIn, actor: Operator, conn: Conn) -> dict[str, int]:
    """まとめて確認（ACK）する。確認＝「担当者が把握した」印で、障害が直ったわけではない。"""
    return {"acknowledged": await alarm_service.acknowledge_many(conn, actor, data.ids)}


@router.post("/alarms/{alarm_id}/ack", response_model=AlarmOut, responses=errors(404))
async def ack(alarm_id: Id, actor: Operator, conn: Conn):
    """確認（ACK）する。"""
    return await alarm_service.acknowledge(conn, actor, alarm_id)


@router.post("/alarms/{alarm_id}/unack", response_model=AlarmOut, responses=errors(404))
async def unack(alarm_id: Id, actor: Operator, conn: Conn):
    """確認を取り消す。"""
    return await alarm_service.unacknowledge(conn, actor, alarm_id)


@router.post("/alarms/{alarm_id}/clear", response_model=AlarmOut, responses=errors(404, 409))
async def manual_clear(alarm_id: Id, data: NoteIn, actor: Operator, conn: Conn):
    """手動復旧（装置からの復旧通知が来ない場合など）。復旧済みなら 409。"""
    return await alarm_service.manual_clear(conn, actor, alarm_id, data.note)


@router.post("/alarms/{alarm_id}/comments", response_model=AlarmEventOut, status_code=201, responses=errors(404))
async def comment(alarm_id: Id, data: CommentIn, actor: Operator, conn: Conn):
    """対応メモを履歴に残す。"""
    return await alarm_service.add_comment(conn, actor, alarm_id, data.note)
