"""
ノード API。HTTP の「リクエスト → レスポンス」の作法をひととおり実装している。

| リクエスト                              | レスポンス                                          |
|-----------------------------------------|-----------------------------------------------------|
| GET  /nodes?layer=ran&limit=50          | 200 + X-Total-Count ヘッダー                        |
| GET  /nodes/1                           | 200 + ETag: "v3"                                    |
| GET  /nodes/1  If-None-Match: "v3"      | 304 Not Modified（ボディなし）                      |
| POST /nodes                             | 201 + Location: /api/v1/nodes/1 + ETag             |
| PATCH /nodes/1  If-Match: "v3"          | 200 + 新しい ETag / 412（先に更新された）/ 428（If-Match なし） |
| DELETE /nodes/1                         | 204 / 409（リンクがつながっている）                 |
| POST /nodes/bulk                        | 207 Multi-Status（行ごとの結果）                    |
"""
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Header, Path, Query, Request, Response
from fastapi.responses import JSONResponse

from app.controllers.http import created, not_modified, parse_if_match, set_etag
from app.dependencies import Conn, Engineer, Reader
from app.schemas.common import OffsetPage, errors
from app.schemas.node import (
    AdminState,
    BulkNodesIn,
    BulkResult,
    InterfaceIn,
    InterfaceOut,
    InterfaceUpdate,
    Layer,
    NodeDetail,
    NodeIn,
    NodeOut,
    NodeSort,
    NodeType,
    NodeUpdate,
    OperState,
    Technology,
)
from app.services import node_service

router = APIRouter(tags=["nodes"])
Id = Annotated[int, Path(ge=1)]


@router.get("/nodes", response_model=OffsetPage[NodeOut])
async def list_nodes(
    _: Reader, conn: Conn, response: Response,
    area_id: Annotated[int | None, Query(ge=1)] = None,
    site_id: Annotated[int | None, Query(ge=1)] = None,
    layer: Layer | None = None,
    node_type: NodeType | None = None,
    technology: Technology | None = None,
    admin_state: AdminState | None = None,
    oper_state: OperState | None = None,
    q: Annotated[str | None, Query(max_length=50, description="ホスト名の部分一致、または IP / CIDR（10.10.1.0/24）")] = None,
    sort: NodeSort = "hostname",
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """ノードの一覧（絞り込み・並び替え・ページング）。"""
    nodes, total = await node_service.list_nodes(
        conn, area_id=area_id, site_id=site_id, layer=layer, node_type=node_type, technology=technology,
        admin_state=admin_state, oper_state=oper_state, q=q, sort=sort, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return OffsetPage(items=nodes, total=total, limit=limit, offset=offset)


@router.post("/nodes", response_model=NodeDetail, status_code=201, responses=errors(409, 422))
async def create_node(data: NodeIn, actor: Engineer, conn: Conn, response: Response):
    """ノードを登録する（インターフェースも同時に登録できる）。"""
    node = await node_service.create_node(conn, actor, data)
    created(response, f"/api/v1/nodes/{node.id}", node.version)
    return node


@router.post("/nodes/bulk", response_model=BulkResult, status_code=207, responses=errors(422))
async def bulk_create(data: BulkNodesIn, actor: Engineer, conn: Conn,
                      atomic: Annotated[bool, Query(description="true: 1 件でも失敗したら全件取り消し")] = False):
    """まとめて登録する。全件成功なら 201、一部失敗なら 207（Multi-Status: 「行ごとに結果が違う」ことを表す）。"""
    result = await node_service.bulk_create(conn, actor, data.items, atomic)
    return JSONResponse(BulkResult.model_validate(asdict(result)).model_dump(), status_code=201 if result.failed == 0 else 207)


@router.get("/nodes/{node_id}", response_model=NodeDetail, responses={304: {"description": "Not Modified"}, **errors(404)})
async def get_node(node_id: Id, request: Request, response: Response, _: Reader, conn: Conn):
    """ノードの詳細。If-None-Match が今の ETag と同じなら 304（本文なし）。"""
    node = await node_service.get_detail(conn, node_id)
    # 注意: oper_state はアラームで変わるが version は変わらない。ETag は「設備情報（台帳）」の版を表す
    if (resp := not_modified(request, node.version)) is not None:
        return resp
    set_etag(response, node.version)
    return node


@router.patch("/nodes/{node_id}", response_model=NodeDetail, responses=errors(404, 409, 412, 428))
async def update_node(node_id: Id, data: NodeUpdate, actor: Engineer, conn: Conn, response: Response,
                      if_match: Annotated[str | None, Header(alias="If-Match")] = None):
    """ノードの一部を変える。If-Match（取得時の ETag）が必須（楽観ロック）。"""
    node = await node_service.update_node(conn, actor, node_id, parse_if_match(if_match), data)
    set_etag(response, node.version)
    return node


@router.delete("/nodes/{node_id}", status_code=204, responses=errors(404, 409))
async def delete_node(node_id: Id, actor: Engineer, conn: Conn):
    """ノードを消す。リンクがつながっていれば 409 NODE_HAS_LINKS。"""
    await node_service.delete_node(conn, actor, node_id)


# ---------------------------------------------------------------- インターフェース
@router.get("/nodes/{node_id}/interfaces", response_model=list[InterfaceOut], responses=errors(404))
async def list_interfaces(node_id: Id, _: Reader, conn: Conn):
    """ノードのインターフェース一覧（つながっているリンク・対向ノードつき）。"""
    return await node_service.list_interfaces(conn, node_id)


@router.post("/nodes/{node_id}/interfaces", response_model=InterfaceOut, status_code=201, responses=errors(404, 409))
async def add_interface(node_id: Id, data: InterfaceIn, _: Engineer, conn: Conn, response: Response):
    """インターフェースを追加する。"""
    itf = await node_service.add_interface(conn, node_id, data)
    created(response, f"/api/v1/interfaces/{itf.id}")
    return itf


@router.patch("/interfaces/{interface_id}", response_model=InterfaceOut, responses=errors(404, 422))
async def update_interface(interface_id: Id, data: InterfaceUpdate, _: Engineer, conn: Conn):
    """速度・説明を変える。リンクの容量より遅くはできない（422 INTERFACE_SPEED_TOO_LOW）。"""
    return await node_service.update_interface(conn, interface_id, data)


@router.delete("/interfaces/{interface_id}", status_code=204, responses=errors(404, 409))
async def delete_interface(interface_id: Id, _: Engineer, conn: Conn):
    """インターフェースを消す。リンクがつながっていれば 409 INTERFACE_IN_USE。"""
    await node_service.delete_interface(conn, interface_id)
