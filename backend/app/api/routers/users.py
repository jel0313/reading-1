"""ユーザー API（管理者向け + 本人向け）。"""
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import AdminActor, Conn, CurrentActor
from app.schemas.common import Page, error_responses
from app.schemas.user import UserOut, UserUpdateByAdmin, UserUpdateSelf
from app.services import user_service

router = APIRouter(prefix="/api/users", tags=["users"])


@router.get("", response_model=Page[UserOut], responses=error_responses(401, 403))
async def list_users(
    actor: AdminActor,  # ← この 1 行で「管理者だけ」が保証される
    conn: Conn,
    q: Annotated[str | None, Query(max_length=100, description="メール・表示名の部分一致")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await user_service.list_users(conn, q, limit, offset)
    return Page(items=[dict(r) for r in rows], total=total, limit=limit, offset=offset)


@router.patch("/me", response_model=UserOut, responses=error_responses(401, 422))
async def update_me(data: UserUpdateSelf, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await user_service.update_self(conn, actor, data))


# 注意: "/me" を "/{user_id}" より先に定義する。逆だと "me" を user_id として解釈しようとして 422 になる。
@router.get("/{user_id}", response_model=UserOut, responses=error_responses(401, 404))
async def get_user(user_id: int, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await user_service.get_user(conn, actor, user_id))


@router.patch("/{user_id}", response_model=UserOut, responses=error_responses(401, 403, 404, 422))
async def update_user(user_id: int, data: UserUpdateByAdmin, actor: AdminActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await user_service.update_by_admin(conn, actor, user_id, data))


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(401, 403, 404))
async def delete_user(user_id: int, actor: AdminActor, conn: Conn):
    await user_service.delete_user(conn, actor, user_id)
