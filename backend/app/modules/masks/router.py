"""
障害マスク API（工事・計画停止の間、対象設備のアラームを画面に上げない）。

  対象の指定 (scope)   : area（エリア全体） / site（局舎） / node / link
  種別・重要度の絞り込み : alarm_types / severities（省略 = すべて）
  期間                : starts_at 〜 ends_at（時間が過ぎれば自動で効かなくなる。定期処理は不要）

  POST /masks/preview   登録せずに「何件のアラームが隠れるか」を確認（トランザクションを最後にロールバックする）
  POST /masks           登録 → 201 + Location
  PATCH /masks/{id}     終了時刻の延長・短縮
  POST /masks/{id}/cancel 取り消し（即時に効かなくなる）
"""
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Path, Query, Response
from pydantic import BaseModel, Field, model_validator

from app.api.deps import Conn, MaskWriter, Reader
from app.api.http import created
from app.api.schemas import InputModel, errors
from app.core.errors import AppError, ErrorCode
from app.infra.audit import audit

router = APIRouter(tags=["masks"])
Id = Annotated[int, Path(ge=1)]
ScopeType = Literal["area", "site", "node", "link"]
MAX_DURATION = timedelta(days=14)
SCOPE_TABLE = {"area": "areas", "site": "sites", "node": "nodes", "link": "links"}


class MaskIn(InputModel):
    name: str = Field(min_length=1, max_length=100, examples=["新宿局 伝送装置更改工事"])
    scope_type: ScopeType
    scope_id: int = Field(ge=1)
    alarm_types: list[str] | None = Field(default=None, max_length=20)
    severities: list[Literal["critical", "major", "minor", "warning"]] | None = None
    starts_at: datetime | None = Field(default=None, description="省略時は今すぐ")
    ends_at: datetime
    reason: str = Field(min_length=1, max_length=500)
    ticket_no: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def check_period(self) -> "MaskIn":
        start = self.starts_at or datetime.now(timezone.utc)
        if self.ends_at.tzinfo is None or (self.starts_at and self.starts_at.tzinfo is None):
            raise ValueError("日時はタイムゾーン付き（例: 2026-12-21T01:00:00+09:00）で指定してください。")
        if self.ends_at <= start:
            raise ValueError("ends_at は starts_at より後にしてください。")
        if self.ends_at - start > MAX_DURATION:
            raise ValueError("マスク期間は最長 14 日です（長期の停止は設備の admin_state を変更してください）。")
        return self


class MaskUpdate(InputModel):
    ends_at: datetime | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=500)


class MaskOut(BaseModel):
    id: int
    name: str
    scope_type: ScopeType
    scope_id: int
    scope_name: str
    alarm_types: list[str] | None
    severities: list[str] | None
    starts_at: datetime
    ends_at: datetime
    reason: str
    ticket_no: str | None
    status: Literal["scheduled", "active", "ended", "cancelled"]
    created_by_name: str | None
    cancelled_at: datetime | None
    created_at: datetime
    masked_alarm_count: int   # 今このマスクで隠れている発生中アラーム数


class PreviewOut(BaseModel):
    affected_nodes: int
    affected_links: int
    active_alarms_to_mask: int
    sample_alarms: list[dict]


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


async def _get(conn: asyncpg.Connection, mask_id: int) -> dict:
    row = await conn.fetchrow(f"SELECT * FROM ({MASK_SELECT}) x WHERE x.id = $1", mask_id)
    if row is None:
        raise AppError(ErrorCode.MASK_NOT_FOUND)
    return dict(row)


async def _insert(conn: asyncpg.Connection, data: MaskIn, user_id: int) -> int:
    # テーブル名は許可リスト(SCOPE_TABLE)から選ぶので、文字列に埋め込んでも安全
    if not await conn.fetchval(f"SELECT 1 FROM {SCOPE_TABLE[data.scope_type]} WHERE id = $1", data.scope_id):
        raise AppError(ErrorCode.MASK_SCOPE_NOT_FOUND, details=[{"scope_type": data.scope_type, "scope_id": data.scope_id}])
    if data.alarm_types:
        known = {r["code"] for r in await conn.fetch("SELECT code FROM alarm_types WHERE code = ANY($1::text[])", data.alarm_types)}
        unknown = sorted(set(data.alarm_types) - known)
        if unknown:
            raise AppError(ErrorCode.ALARM_TYPE_UNKNOWN, details=[{"alarm_types": unknown}])
    return await conn.fetchval(
        """INSERT INTO masks (name, scope_type, scope_id, alarm_types, severities, starts_at, ends_at, reason, ticket_no, created_by)
           VALUES ($1, $2, $3, $4, $5, COALESCE($6, now()), $7, $8, $9, $10) RETURNING id""",
        data.name, data.scope_type, data.scope_id, data.alarm_types, data.severities, data.starts_at, data.ends_at,
        data.reason, data.ticket_no, user_id)


@router.get("/masks", response_model=list[MaskOut])
async def list_masks(_: Reader, conn: Conn,
                     status: Literal["active", "scheduled", "ended", "cancelled", "current", "all"] = "current",
                     limit: Annotated[int, Query(ge=1, le=500)] = 100):
    """status=current（既定）は「実施中 + 予定」。"""
    cond = {"current": "x.status IN ('active', 'scheduled')", "all": "TRUE"}.get(status, "x.status = $2")
    params = [limit] if status in ("current", "all") else [limit, status]
    rows = await conn.fetch(f"SELECT * FROM ({MASK_SELECT}) x WHERE {cond} ORDER BY x.starts_at DESC LIMIT $1", *params)
    return [dict(r) for r in rows]


@router.post("/masks/preview", response_model=PreviewOut, responses=errors(422))
async def preview(data: MaskIn, actor: MaskWriter, conn: Conn):
    """
    「仮に登録したら」をそのまま DB で計算し、最後にロールバックして何も残さない（ドライラン）。
    同じ判定ロジック（matching_mask 関数）を使うので、プレビューと本番の結果が食い違わない。
    """
    tx = conn.transaction()
    await tx.start()
    try:
        mask_id = await _insert(conn, data, actor.id)
        at = data.starts_at or datetime.now(timezone.utc)
        alarms = await conn.fetch(
            """SELECT a.id, a.alarm_type, a.severity, COALESCE(n.hostname, l.name) AS source_name
               FROM alarms a LEFT JOIN nodes n ON n.id = a.node_id LEFT JOIN links l ON l.id = a.link_id
               WHERE a.state = 'active' AND matching_mask(a.node_id, a.link_id, a.alarm_type, a.severity, $2) = $1
               ORDER BY severity_rank(a.severity) DESC, a.id""",
            mask_id, at)
        nodes = await conn.fetchval(
            """SELECT COUNT(*) FROM nodes n JOIN sites s ON s.id = n.site_id
               WHERE ($1 = 'area' AND s.area_id = $2) OR ($1 = 'site' AND s.id = $2) OR ($1 = 'node' AND n.id = $2)
                  OR ($1 = 'link' AND n.id IN (SELECT a_node_id FROM links WHERE id = $2 UNION SELECT z_node_id FROM links WHERE id = $2))""",
            data.scope_type, data.scope_id)
        links = await conn.fetchval(
            """SELECT COUNT(*) FROM links l WHERE ($1 = 'link' AND l.id = $2) OR ($1 <> 'link' AND EXISTS (
                   SELECT 1 FROM nodes n JOIN sites s ON s.id = n.site_id WHERE n.id IN (l.a_node_id, l.z_node_id)
                   AND (($1 = 'area' AND s.area_id = $2) OR ($1 = 'site' AND s.id = $2) OR ($1 = 'node' AND n.id = $2))))""",
            data.scope_type, data.scope_id)
    finally:
        await tx.rollback()  # ← ここがポイント。登録したマスクは消える
    return PreviewOut(affected_nodes=nodes, affected_links=links, active_alarms_to_mask=len(alarms),
                      sample_alarms=[dict(a) for a in alarms[:20]])


@router.post("/masks", response_model=MaskOut, status_code=201, responses=errors(422))
async def create_mask(data: MaskIn, actor: MaskWriter, conn: Conn, response: Response):
    async with conn.transaction():
        mask_id = await _insert(conn, data, actor.id)
        await audit(conn, "mask.created", actor_id=actor.id, target_type="mask", target_id=mask_id,
                    detail={"scope": f"{data.scope_type}:{data.scope_id}", "ends_at": data.ends_at.isoformat()}, ip=actor.ip)
    created(response, f"/api/v1/masks/{mask_id}")
    return await _get(conn, mask_id)


@router.get("/masks/{mask_id}", response_model=MaskOut, responses=errors(404))
async def get_mask(mask_id: Id, _: Reader, conn: Conn):
    return await _get(conn, mask_id)


@router.patch("/masks/{mask_id}", response_model=MaskOut, responses=errors(404, 409, 422))
async def update_mask(mask_id: Id, data: MaskUpdate, actor: MaskWriter, conn: Conn):
    current = await _get(conn, mask_id)
    if current["status"] in ("ended", "cancelled"):
        raise AppError(ErrorCode.MASK_ALREADY_ENDED)
    if data.ends_at is not None:
        if data.ends_at <= max(current["starts_at"], datetime.now(timezone.utc)):
            raise AppError(ErrorCode.VALIDATION_ERROR, "ends_at は現在時刻・開始時刻より後にしてください。")
        if data.ends_at - current["starts_at"] > MAX_DURATION:
            raise AppError(ErrorCode.VALIDATION_ERROR, "マスク期間は最長 14 日です。")
    await conn.execute("UPDATE masks SET ends_at = COALESCE($2, ends_at), reason = COALESCE($3, reason) WHERE id = $1",
                       mask_id, data.ends_at, data.reason)
    await audit(conn, "mask.updated", actor_id=actor.id, target_type="mask", target_id=mask_id,
                detail=data.model_dump(mode="json", exclude_none=True), ip=actor.ip)
    return await _get(conn, mask_id)


@router.post("/masks/{mask_id}/cancel", response_model=MaskOut, responses=errors(404, 409))
async def cancel_mask(mask_id: Id, actor: MaskWriter, conn: Conn):
    updated = await conn.fetchval(
        "UPDATE masks SET cancelled_at = now() WHERE id = $1 AND cancelled_at IS NULL AND ends_at > now() RETURNING id", mask_id)
    if updated is None:
        await _get(conn, mask_id)  # 存在しなければ 404
        raise AppError(ErrorCode.MASK_ALREADY_ENDED)
    await audit(conn, "mask.cancelled", actor_id=actor.id, target_type="mask", target_id=mask_id, ip=actor.ip)
    return await _get(conn, mask_id)
