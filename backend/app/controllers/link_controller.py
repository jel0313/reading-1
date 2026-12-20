"""リンク（ノード間の接続）API。登録時の検証は app/services/link_service.py。"""
from typing import Annotated

from fastapi import APIRouter, Header, Path, Query, Request, Response

from app.controllers.http import created, not_modified, parse_if_match, set_etag
from app.dependencies import Conn, Engineer, Reader
from app.schemas.common import OffsetPage, errors
from app.schemas.link import LinkIn, LinkOper, LinkOut, LinkSort, LinkType, LinkTypeRule, LinkUpdate
from app.services import link_service

router = APIRouter(tags=["links"])
Id = Annotated[int, Path(ge=1)]


@router.get("/link-types", response_model=list[LinkTypeRule])
async def link_types(_: Reader, conn: Conn):
    """どのリンク種別でどのノード種別をつなげるか（画面のプルダウン用）。"""
    return await link_service.list_rules(conn)


@router.get("/links", response_model=OffsetPage[LinkOut])
async def list_links(
    _: Reader, conn: Conn, response: Response,
    link_type: LinkType | None = None,
    node_id: Annotated[int | None, Query(ge=1, description="このノードにつながるリンク")] = None,
    area_id: Annotated[int | None, Query(ge=1)] = None,
    oper_state: LinkOper | None = None,
    min_utilization: Annotated[float | None, Query(ge=0, le=100, description="使用率がこれ以上のリンク")] = None,
    q: Annotated[str | None, Query(max_length=60)] = None,
    sort: LinkSort = "name",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """リンクの一覧（最新の使用率つき）。"""
    links, total = await link_service.list_links(
        conn, link_type=link_type, node_id=node_id, area_id=area_id, oper_state=oper_state,
        min_utilization=min_utilization, q=q, sort=sort, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return OffsetPage(items=links, total=total, limit=limit, offset=offset)


@router.post("/links", response_model=LinkOut, status_code=201, responses=errors(404, 409, 422))
async def create_link(data: LinkIn, actor: Engineer, conn: Conn, response: Response):
    """リンクを登録する（種別と装置の組み合わせ・容量・インターフェースの空きを検証）。"""
    link = await link_service.create_link(conn, actor, data)
    created(response, f"/api/v1/links/{link.id}", link.version)
    return link


@router.get("/links/{link_id}", response_model=LinkOut, responses=errors(404))
async def get_link(link_id: Id, request: Request, response: Response, _: Reader, conn: Conn):
    """リンクの詳細（ETag つき。変わっていなければ 304）。"""
    link = await link_service.get_link(conn, link_id)
    if (resp := not_modified(request, link.version)) is not None:
        return resp
    set_etag(response, link.version)
    return link


@router.patch("/links/{link_id}", response_model=LinkOut, responses=errors(404, 412, 422, 428))
async def update_link(link_id: Id, data: LinkUpdate, actor: Engineer, conn: Conn, response: Response,
                      if_match: Annotated[str | None, Header(alias="If-Match")] = None):
    """リンクの一部を変える。If-Match（取得時の ETag）が必須（楽観ロック）。"""
    link = await link_service.update_link(conn, actor, link_id, parse_if_match(if_match), data)
    set_etag(response, link.version)
    return link


@router.delete("/links/{link_id}", status_code=204, responses=errors(404))
async def delete_link(link_id: Id, actor: Engineer, conn: Conn):
    """リンクを消す。"""
    await link_service.delete_link(conn, actor, link_id)
