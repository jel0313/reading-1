"""
カタログ API。

公開 API（ログイン不要）:   GET /categories, GET /products, GET /products/{id}
出店者 API（ショップ権限）: /shops/{shop_id}/products/...

【ETag と 304 Not Modified】
  1回目: GET /products/1 → 200 + ETag: "abc"
  2回目: GET /products/1 + If-None-Match: "abc" → 内容が同じなら 304（ボディなし）
  → 通信量を削減でき、ブラウザ・CDN のキャッシュと相性が良い。
"""
import hashlib
import json
from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, Query, Request, Response, UploadFile

from app.api.deps import Conn, ShopContext, shop_perm
from app.api.schemas import OffsetPage, errors
from app.core.permissions import Perm
from app.modules.catalog import repo, service
from app.modules.catalog.schemas import (
    CategoryNode,
    ProductCreate,
    ProductDetail,
    ProductStatus,
    ProductSummary,
    ProductUpdate,
    SearchResult,
    SortKey,
    VariantIn,
    VariantUpdate,
)

router = APIRouter(tags=["catalog"])
Id = Annotated[int, Path(ge=1)]


@router.get("/categories", response_model=list[CategoryNode])
async def categories():
    return await service.category_tree()


@router.get("/products", response_model=SearchResult, responses=errors(400))
async def search_products(
    conn: Conn,
    q: Annotated[str | None, Query(max_length=100)] = None,
    category_id: Annotated[int | None, Query(ge=1)] = None,
    shop_id: Annotated[int | None, Query(ge=1)] = None,
    min_price: Annotated[int | None, Query(ge=0)] = None,
    max_price: Annotated[int | None, Query(ge=0)] = None,
    in_stock: bool = False,
    sort: SortKey = "new",
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    limit: Annotated[int, Query(ge=1, le=60)] = 24,
):
    return await service.search(conn, q=q, category_id=category_id, shop_id=shop_id, min_price=min_price,
                                max_price=max_price, in_stock=in_stock, sort=sort, cursor=cursor, limit=limit)


@router.get("/products/{product_id}", response_model=ProductDetail, responses={304: {"description": "Not Modified"}, **errors(404)})
async def product_detail(product_id: Id, request: Request, response: Response):
    data = await service.public_product(product_id)
    body = ProductDetail.model_validate(data).model_dump(mode="json")
    etag = '"' + hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:32] + '"'
    headers = {"ETag": etag, "Cache-Control": "public, max-age=60"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    return body


# ---------------------------------------------------------------- 出店者向け
ProductRead = Annotated[ShopContext, Depends(shop_perm(Perm.PRODUCT_READ))]
ProductWrite = Annotated[ShopContext, Depends(shop_perm(Perm.PRODUCT_WRITE))]


@router.get("/shops/{shop_id}/products", response_model=OffsetPage[ProductSummary])
async def shop_products(ctx: ProductRead, conn: Conn, status: ProductStatus | None = None,
                        q: Annotated[str | None, Query(max_length=100)] = None,
                        limit: Annotated[int, Query(ge=1, le=100)] = 20, offset: Annotated[int, Query(ge=0)] = 0):
    rows, total = await repo.list_for_shop(conn, ctx.shop_id, status=status, q=q, limit=limit, offset=offset)
    return OffsetPage(items=[{**dict(r), "thumbnail_url": None} for r in rows], total=total, limit=limit, offset=offset)


@router.post("/shops/{shop_id}/products", response_model=ProductDetail, status_code=201, responses=errors(403, 404, 409))
async def create_product(data: ProductCreate, ctx: ProductWrite, conn: Conn):
    return await service.create_product(conn, ctx, data)


@router.get("/shops/{shop_id}/products/{product_id}", response_model=ProductDetail, responses=errors(404))
async def get_shop_product(product_id: Id, ctx: ProductRead, conn: Conn):
    return await service.get_for_shop(conn, ctx.shop_id, product_id)


@router.patch("/shops/{shop_id}/products/{product_id}", response_model=ProductDetail, responses=errors(404, 409, 422))
async def update_product(product_id: Id, data: ProductUpdate, ctx: ProductWrite, conn: Conn):
    return await service.update_product(conn, ctx, product_id, data)


@router.delete("/shops/{shop_id}/products/{product_id}", status_code=204, responses=errors(404))
async def delete_product(product_id: Id, ctx: ProductWrite, conn: Conn):
    await service.delete_product(conn, ctx, product_id)


@router.post("/shops/{shop_id}/products/{product_id}/variants", response_model=ProductDetail, status_code=201,
             responses=errors(404, 409))
async def add_variant(product_id: Id, data: VariantIn, ctx: ProductWrite, conn: Conn):
    return await service.add_variant(conn, ctx, product_id, data)


@router.patch("/shops/{shop_id}/variants/{variant_id}", response_model=ProductDetail, responses=errors(404))
async def update_variant(variant_id: Id, data: VariantUpdate, ctx: ProductWrite, conn: Conn):
    return await service.update_variant(conn, ctx, variant_id, data)


@router.post("/shops/{shop_id}/products/{product_id}/images", response_model=ProductDetail, status_code=201,
             responses=errors(404, 413, 415))
async def upload_image(product_id: Id, ctx: ProductWrite, conn: Conn, file: UploadFile = File(...)):
    """multipart/form-data で画像をアップロード（PNG / JPEG / WebP / GIF, 5MB まで）。"""
    data = await file.read()
    return await service.upload_image(conn, ctx, product_id, data)


@router.delete("/shops/{shop_id}/products/{product_id}/images/{image_id}", status_code=204, responses=errors(404))
async def delete_image(product_id: Id, image_id: Id, ctx: ProductWrite, conn: Conn):
    await service.delete_image(conn, ctx, product_id, image_id)
