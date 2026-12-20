"""
エリア・局舎の CRUD。

いちばん素直な CRUD なので、リクエスト → レスポンスの基本形を確認するのに向いている:
  GET    /areas            一覧            200
  POST   /areas            作成            201 + Location ヘッダー
  PATCH  /areas/{id}       部分更新        200
  DELETE /areas/{id}       削除            204（ボディなし）／ 局舎が残っていれば 409
"""
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Path, Query, Response
from pydantic import BaseModel, Field

from app.api.deps import Conn, Engineer, Reader
from app.api.http import created
from app.api.schemas import InputModel, OffsetPage, errors
from app.api.sql import Where, build_update_set
from app.core.errors import AppError, ErrorCode
from app.infra.audit import audit

router = APIRouter(tags=["facilities"])
Id = Annotated[int, Path(ge=1)]
SiteType = Literal["core_dc", "central_office", "base_station"]


# ---------------------------------------------------------------- スキーマ
class AreaIn(InputModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,19}$", examples=["KANTO"])
    name: str = Field(min_length=1, max_length=50, examples=["関東"])


class AreaUpdate(InputModel):
    name: str = Field(min_length=1, max_length=50)


class AreaOut(BaseModel):
    id: int
    code: str
    name: str
    site_count: int = 0
    node_count: int = 0
    created_at: datetime


class SiteIn(InputModel):
    area_id: int = Field(ge=1)
    code: str = Field(pattern=r"^[A-Z]{3}-[A-Z0-9]{2,12}$", examples=["TKY-BS0001"])
    name: str = Field(min_length=1, max_length=100)
    site_type: SiteType
    prefecture: str = Field(min_length=2, max_length=10)
    address: str = Field(default="", max_length=200)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)


class SiteUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    address: str | None = Field(default=None, max_length=200)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)


class SiteOut(BaseModel):
    id: int
    area_id: int
    area_code: str
    code: str
    name: str
    site_type: SiteType
    prefecture: str
    address: str
    latitude: Decimal | None
    longitude: Decimal | None
    node_count: int = 0
    created_at: datetime


# ---------------------------------------------------------------- エリア
AREA_SQL = """
    SELECT a.id, a.code, a.name, a.created_at,
           (SELECT COUNT(*) FROM sites s WHERE s.area_id = a.id) AS site_count,
           (SELECT COUNT(*) FROM nodes n JOIN sites s ON s.id = n.site_id WHERE s.area_id = a.id) AS node_count
    FROM areas a
"""


@router.get("/areas", response_model=list[AreaOut])
async def list_areas(_: Reader, conn: Conn):
    return [dict(r) for r in await conn.fetch(AREA_SQL + " ORDER BY a.id")]


@router.post("/areas", response_model=AreaOut, status_code=201, responses=errors(409, 422))
async def create_area(data: AreaIn, actor: Engineer, conn: Conn, response: Response):
    try:
        area_id = await conn.fetchval("INSERT INTO areas (code, name) VALUES ($1, $2) RETURNING id", data.code, data.name)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.DUPLICATE_CODE, details=[{"field": "code", "value": data.code}])
    await audit(conn, "area.created", actor_id=actor.id, target_type="area", target_id=area_id)
    created(response, f"/api/v1/areas/{area_id}")
    return dict(await conn.fetchrow(AREA_SQL + " WHERE a.id = $1", area_id))


@router.patch("/areas/{area_id}", response_model=AreaOut, responses=errors(404))
async def update_area(area_id: Id, data: AreaUpdate, _: Engineer, conn: Conn):
    if not await conn.fetchval("UPDATE areas SET name = $2 WHERE id = $1 RETURNING id", area_id, data.name):
        raise AppError(ErrorCode.AREA_NOT_FOUND)
    return dict(await conn.fetchrow(AREA_SQL + " WHERE a.id = $1", area_id))


@router.delete("/areas/{area_id}", status_code=204, responses=errors(404, 409))
async def delete_area(area_id: Id, actor: Engineer, conn: Conn):
    try:
        result = await conn.execute("DELETE FROM areas WHERE id = $1", area_id)
    except asyncpg.ForeignKeyViolationError:  # sites.area_id が ON DELETE RESTRICT なので DB が拒否する
        raise AppError(ErrorCode.AREA_HAS_SITES)
    if result == "DELETE 0":
        raise AppError(ErrorCode.AREA_NOT_FOUND)
    await audit(conn, "area.deleted", actor_id=actor.id, target_type="area", target_id=area_id)


# ---------------------------------------------------------------- 局舎
SITE_SQL = """
    SELECT s.*, a.code AS area_code, (SELECT COUNT(*) FROM nodes n WHERE n.site_id = s.id) AS node_count,
           COUNT(*) OVER() AS total_count
    FROM sites s JOIN areas a ON a.id = s.area_id
"""


@router.get("/sites", response_model=OffsetPage[SiteOut])
async def list_sites(_: Reader, conn: Conn, response: Response,
                     area_id: Annotated[int | None, Query(ge=1)] = None, site_type: SiteType | None = None,
                     q: Annotated[str | None, Query(max_length=50)] = None,
                     limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0):
    w = Where()
    if area_id:
        w.add("s.area_id = {}", area_id)
    if site_type:
        w.add("s.site_type = {}", site_type)
    if q:
        w.add("(s.code ILIKE {} OR s.name ILIKE {})", f"%{q}%", f"%{q}%")
    lim, off = w.param(limit), w.param(offset)
    rows = await conn.fetch(f"{SITE_SQL} WHERE {w.sql} ORDER BY s.code LIMIT {lim} OFFSET {off}", *w.params)
    total = rows[0]["total_count"] if rows else 0
    response.headers["X-Total-Count"] = str(total)  # 件数をヘッダーでも返す（一覧 API でよくある慣習）
    return OffsetPage(items=[dict(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/sites/{site_id}", response_model=SiteOut, responses=errors(404))
async def get_site(site_id: Id, _: Reader, conn: Conn):
    row = await conn.fetchrow(SITE_SQL + " WHERE s.id = $1", site_id)
    if row is None:
        raise AppError(ErrorCode.SITE_NOT_FOUND)
    return dict(row)


@router.post("/sites", response_model=SiteOut, status_code=201, responses=errors(409, 422))
async def create_site(data: SiteIn, actor: Engineer, conn: Conn, response: Response):
    try:
        site_id = await conn.fetchval(
            """INSERT INTO sites (area_id, code, name, site_type, prefecture, address, latitude, longitude)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING id""",
            data.area_id, data.code, data.name, data.site_type, data.prefecture, data.address, data.latitude, data.longitude)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.DUPLICATE_CODE, details=[{"field": "code", "value": data.code}])
    except asyncpg.ForeignKeyViolationError:
        raise AppError(ErrorCode.AREA_NOT_FOUND, details=[{"field": "area_id", "value": data.area_id}])
    await audit(conn, "site.created", actor_id=actor.id, target_type="site", target_id=site_id)
    created(response, f"/api/v1/sites/{site_id}")
    return dict(await conn.fetchrow(SITE_SQL + " WHERE s.id = $1", site_id))


@router.patch("/sites/{site_id}", response_model=SiteOut, responses=errors(404))
async def update_site(site_id: Id, data: SiteUpdate, _: Engineer, conn: Conn):
    fields = data.model_dump(exclude_unset=True)
    set_sql, values = build_update_set(fields, {"name", "address", "latitude", "longitude"}, start=2)
    if set_sql and not await conn.fetchval(f"UPDATE sites SET {set_sql} WHERE id = $1 RETURNING id", site_id, *values):
        raise AppError(ErrorCode.SITE_NOT_FOUND)
    return await get_site(site_id, _, conn)


@router.delete("/sites/{site_id}", status_code=204, responses=errors(404, 409))
async def delete_site(site_id: Id, actor: Engineer, conn: Conn):
    try:
        result = await conn.execute("DELETE FROM sites WHERE id = $1", site_id)
    except asyncpg.ForeignKeyViolationError:
        raise AppError(ErrorCode.SITE_HAS_NODES)
    if result == "DELETE 0":
        raise AppError(ErrorCode.SITE_NOT_FOUND)
    await audit(conn, "site.deleted", actor_id=actor.id, target_type="site", target_id=site_id)
