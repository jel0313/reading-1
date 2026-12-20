"""ショップ API。/shops/{shop_id}/... はすべて shop_perm() でテナント権限をチェックする。"""
from typing import Annotated

from fastapi import APIRouter, Depends, Path

from app.api.deps import Conn, CurrentUser, ShopContext, shop_perm
from app.api.schemas import errors
from app.core.permissions import Perm
from app.modules.shops import service
from app.modules.shops.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyOut,
    MemberAdd,
    MemberOut,
    MemberUpdate,
    ShopCreate,
    ShopOut,
    ShopUpdate,
)

router = APIRouter(tags=["shops"])
Id = Annotated[int, Path(ge=1)]


@router.post("/shops", response_model=ShopOut, status_code=201, responses=errors(403, 409))
async def create_shop(data: ShopCreate, user: CurrentUser, conn: Conn):
    """出店申請。作成直後は status=pending で、管理者の承認後に active になる。"""
    return await service.create_shop(conn, user, data)


@router.get("/shops/mine", response_model=list[ShopOut])
async def my_shops(user: CurrentUser, conn: Conn):
    return await service.list_my_shops(conn, user)


@router.get("/shops/by-slug/{slug}", response_model=ShopOut, responses=errors(404))
async def public_shop(slug: str, conn: Conn):
    return await service.get_public_shop(conn, slug)


@router.get("/shops/{shop_id}", response_model=ShopOut, responses=errors(403, 404))
async def get_shop(shop_id: Id, ctx: Annotated[ShopContext, Depends(shop_perm(Perm.PRODUCT_READ))], user: CurrentUser, conn: Conn):
    return await service.get_my_shop(conn, user, shop_id)


@router.patch("/shops/{shop_id}", response_model=ShopOut, responses=errors(403, 404))
async def update_shop(shop_id: Id, data: ShopUpdate, ctx: Annotated[ShopContext, Depends(shop_perm(Perm.SHOP_UPDATE))],
                      user: CurrentUser, conn: Conn):
    await service.update_shop(conn, ctx, data)
    return await service.get_my_shop(conn, user, shop_id)


@router.get("/shops/{shop_id}/members", response_model=list[MemberOut])
async def list_members(ctx: Annotated[ShopContext, Depends(shop_perm(Perm.PRODUCT_READ))], conn: Conn):
    return await service.list_members(conn, ctx.shop_id)


@router.post("/shops/{shop_id}/members", response_model=list[MemberOut], status_code=201, responses=errors(403, 404, 409))
async def add_member(data: MemberAdd, ctx: Annotated[ShopContext, Depends(shop_perm(Perm.MEMBER_MANAGE))], conn: Conn):
    await service.add_member(conn, ctx, data.email, data.role)
    return await service.list_members(conn, ctx.shop_id)


@router.patch("/shops/{shop_id}/members/{user_id}", response_model=list[MemberOut], responses=errors(403, 404, 409))
async def update_member(user_id: Id, data: MemberUpdate, ctx: Annotated[ShopContext, Depends(shop_perm(Perm.MEMBER_MANAGE))], conn: Conn):
    await service.update_member(conn, ctx, user_id, data.role)
    return await service.list_members(conn, ctx.shop_id)


@router.delete("/shops/{shop_id}/members/{user_id}", status_code=204, responses=errors(403, 404, 409))
async def remove_member(user_id: Id, ctx: Annotated[ShopContext, Depends(shop_perm(Perm.MEMBER_MANAGE))], conn: Conn):
    await service.remove_member(conn, ctx, user_id)


@router.get("/shops/{shop_id}/api-keys", response_model=list[ApiKeyOut])
async def list_api_keys(ctx: Annotated[ShopContext, Depends(shop_perm(Perm.APIKEY_MANAGE))], conn: Conn):
    return await service.list_api_keys(conn, ctx.shop_id)


@router.post("/shops/{shop_id}/api-keys", response_model=ApiKeyCreated, status_code=201, responses=errors(403, 422))
async def create_api_key(data: ApiKeyCreate, ctx: Annotated[ShopContext, Depends(shop_perm(Perm.APIKEY_MANAGE))], conn: Conn):
    return await service.create_api_key(conn, ctx, data)


@router.delete("/shops/{shop_id}/api-keys/{key_id}", status_code=204, responses=errors(403, 404))
async def revoke_api_key(key_id: Id, ctx: Annotated[ShopContext, Depends(shop_perm(Perm.APIKEY_MANAGE))], conn: Conn):
    await service.revoke_api_key(conn, ctx, key_id)
