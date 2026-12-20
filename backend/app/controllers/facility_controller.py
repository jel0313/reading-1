"""
エリア・局舎 API。いちばん素直な CRUD なので、リクエスト → レスポンスの基本形を確認するのに向いている。

  GET    /areas            一覧            200
  POST   /areas            作成            201 + Location ヘッダー
  PATCH  /areas/{id}       部分更新        200
  DELETE /areas/{id}       削除            204（ボディなし）／ 局舎が残っていれば 409
"""
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.controllers.http import created
from app.dependencies import Conn, Engineer, Reader
from app.schemas.common import OffsetPage, errors
from app.schemas.facility import AreaIn, AreaOut, AreaUpdate, SiteIn, SiteOut, SiteType, SiteUpdate
from app.services import facility_service

router = APIRouter(tags=["facilities"])
Id = Annotated[int, Path(ge=1)]


# ---------------------------------------------------------------- エリア
@router.get("/areas", response_model=list[AreaOut])
async def list_areas(_: Reader, conn: Conn):
    """エリアの一覧（局舎数・ノード数つき）。"""
    return await facility_service.list_areas(conn)


@router.post("/areas", response_model=AreaOut, status_code=201, responses=errors(409, 422))
async def create_area(data: AreaIn, actor: Engineer, conn: Conn, response: Response):
    """エリアを作る。コードが重複していれば 409 DUPLICATE_CODE。"""
    area = await facility_service.create_area(conn, actor, data)
    created(response, f"/api/v1/areas/{area.id}")
    return area


@router.patch("/areas/{area_id}", response_model=AreaOut, responses=errors(404))
async def update_area(area_id: Id, data: AreaUpdate, _: Engineer, conn: Conn):
    """エリアの名前を変える。"""
    return await facility_service.update_area(conn, area_id, data)


@router.delete("/areas/{area_id}", status_code=204, responses=errors(404, 409))
async def delete_area(area_id: Id, actor: Engineer, conn: Conn):
    """エリアを消す。局舎が残っていれば 409 AREA_HAS_SITES。"""
    await facility_service.delete_area(conn, actor, area_id)


# ---------------------------------------------------------------- 局舎
@router.get("/sites", response_model=OffsetPage[SiteOut])
async def list_sites(_: Reader, conn: Conn, response: Response,
                     area_id: Annotated[int | None, Query(ge=1)] = None, site_type: SiteType | None = None,
                     q: Annotated[str | None, Query(max_length=50)] = None,
                     limit: Annotated[int, Query(ge=1, le=500)] = 100, offset: Annotated[int, Query(ge=0)] = 0):
    """局舎の一覧。全件数は本文の total と X-Total-Count ヘッダーの両方で返す。"""
    sites, total = await facility_service.list_sites(conn, area_id=area_id, site_type=site_type, q=q, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return OffsetPage(items=sites, total=total, limit=limit, offset=offset)


@router.get("/sites/{site_id}", response_model=SiteOut, responses=errors(404))
async def get_site(site_id: Id, _: Reader, conn: Conn):
    """局舎を 1 件。"""
    return await facility_service.get_site(conn, site_id)


@router.post("/sites", response_model=SiteOut, status_code=201, responses=errors(409, 422))
async def create_site(data: SiteIn, actor: Engineer, conn: Conn, response: Response):
    """局舎を作る。存在しないエリアなら 404 AREA_NOT_FOUND。"""
    site = await facility_service.create_site(conn, actor, data)
    created(response, f"/api/v1/sites/{site.id}")
    return site


@router.patch("/sites/{site_id}", response_model=SiteOut, responses=errors(404))
async def update_site(site_id: Id, data: SiteUpdate, _: Engineer, conn: Conn):
    """局舎の一部の項目を変える（送った項目だけ変わる）。"""
    return await facility_service.update_site(conn, site_id, data)


@router.delete("/sites/{site_id}", status_code=204, responses=errors(404, 409))
async def delete_site(site_id: Id, actor: Engineer, conn: Conn):
    """局舎を消す。ノードが残っていれば 409 SITE_HAS_NODES。"""
    await facility_service.delete_site(conn, actor, site_id)
