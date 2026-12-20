"""本人向けユーザー API（プロフィール・住所録）。"""
from typing import Annotated

from fastapi import APIRouter, Path

from app.api.deps import Conn, CurrentUser
from app.api.schemas import errors
from app.core.errors import AppError, ErrorCode
from app.modules.users import repo
from app.modules.users.schemas import (
    AddressIn,
    AddressOut,
    AddressUpdate,
    UserOut,
    UserUpdateSelf,
)

router = APIRouter(prefix="/users/me", tags=["users"])
Id = Annotated[int, Path(ge=1)]


@router.patch("", response_model=UserOut)
async def update_me(data: UserUpdateSelf, user: CurrentUser, conn: Conn):
    return dict(await repo.update(conn, user.user_id, data.model_dump()))


@router.get("/addresses", response_model=list[AddressOut])
async def list_addresses(user: CurrentUser, conn: Conn):
    return [dict(r) for r in await repo.list_addresses(conn, user.user_id)]


@router.post("/addresses", response_model=AddressOut, status_code=201)
async def create_address(data: AddressIn, user: CurrentUser, conn: Conn):
    async with conn.transaction():
        # 最初の住所は自動でデフォルトにする
        if not await repo.list_addresses(conn, user.user_id):
            data.is_default = True
        if data.is_default:
            await repo.clear_default_address(conn, user.user_id)
        return dict(await repo.create_address(conn, user.user_id, data.model_dump()))


@router.patch("/addresses/{address_id}", response_model=AddressOut, responses=errors(404))
async def update_address(address_id: Id, data: AddressUpdate, user: CurrentUser, conn: Conn):
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    async with conn.transaction():
        if fields.get("is_default"):
            await repo.clear_default_address(conn, user.user_id)
        row = await repo.update_address(conn, user.user_id, address_id, fields)
    if row is None:
        raise AppError(ErrorCode.ADDRESS_NOT_FOUND)
    return dict(row)


@router.delete("/addresses/{address_id}", status_code=204, responses=errors(404))
async def delete_address(address_id: Id, user: CurrentUser, conn: Conn):
    if not await repo.delete_address(conn, user.user_id, address_id):
        raise AppError(ErrorCode.ADDRESS_NOT_FOUND)
