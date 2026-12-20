"""在庫 API（出店者・API キー向け）。"""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field

from app.api.deps import Conn, ShopContext, shop_perm
from app.api.schemas import InputModel, OffsetPage, errors
from app.core.permissions import Perm
from app.modules.inventory import service

router = APIRouter(prefix="/shops/{shop_id}/inventory", tags=["inventory"])
InvWrite = Annotated[ShopContext, Depends(shop_perm(Perm.INVENTORY_WRITE))]
InvRead = Annotated[ShopContext, Depends(shop_perm(Perm.PRODUCT_READ))]


class InventoryRow(BaseModel):
    variant_id: int
    sku: str
    variant_name: str
    product_id: int
    product_name: str
    on_hand: int
    reserved: int
    available: int
    updated_at: datetime


class AdjustIn(InputModel):
    delta: int = Field(ge=-1_000_000, le=1_000_000, description="増減数（入荷=プラス, 破損=マイナス）")
    note: str = Field(default="", max_length=100)


class AdjustOut(BaseModel):
    variant_id: int
    on_hand: int
    reserved: int
    available: int


class BulkItem(InputModel):
    sku: str = Field(min_length=1, max_length=64)
    on_hand: int = Field(ge=0, le=1_000_000)


class BulkIn(InputModel):
    items: list[BulkItem] = Field(min_length=1, max_length=500)


class BulkOut(BaseModel):
    updated: int
    errors: list[dict]


class Movement(BaseModel):
    id: int
    delta_on_hand: int
    delta_reserved: int
    reason: str
    ref_type: str | None
    ref_id: str | None
    actor_id: int | None
    created_at: datetime


@router.get("", response_model=OffsetPage[InventoryRow])
async def list_inventory(ctx: InvRead, conn: Conn, low_stock: bool = False,
                         limit: Annotated[int, Query(ge=1, le=200)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
    items, total = await service.list_inventory(conn, ctx.shop_id, low_stock_only=low_stock, limit=limit, offset=offset)
    return OffsetPage(items=items, total=total, limit=limit, offset=offset)


@router.post("/{variant_id}/adjust", response_model=AdjustOut, responses=errors(404, 409))
async def adjust(variant_id: Annotated[int, Path(ge=1)], data: AdjustIn, ctx: InvWrite, conn: Conn):
    return await service.adjust(conn, ctx.shop_id, variant_id, data.delta, data.note, ctx.actor.id_for_audit)


@router.put("", response_model=BulkOut, responses=errors(403))
async def bulk_set(data: BulkIn, ctx: InvWrite, conn: Conn):
    """外部の在庫管理システムから API キーで一括同期する想定（X-API-Key ヘッダー）。"""
    return await service.bulk_set(conn, ctx.shop_id, [i.model_dump() for i in data.items], ctx.actor.id_for_audit)


@router.get("/{variant_id}/movements", response_model=list[Movement])
async def movements(variant_id: Annotated[int, Path(ge=1)], ctx: InvRead, conn: Conn,
                    limit: Annotated[int, Query(ge=1, le=200)] = 50):
    return await service.movements(conn, ctx.shop_id, variant_id, limit)
