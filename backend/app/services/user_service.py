"""
ユーザー管理のビジネスロジック。

【認可の 2 つの考え方】
- ロールベース（RBAC）: 「admin なら全ユーザーを見られる」のように役割で決める。→ このファイル
- リソースベース     : 「このプロジェクトのメンバーなら見られる」のようにデータとの関係で決める。→ project_service
"""
import asyncpg

from app.core.actor import Actor
from app.core.errors import AppError, ErrorCode
from app.repositories import audit_repo, token_repo, user_repo
from app.schemas.user import UserUpdateByAdmin, UserUpdateSelf


async def list_users(conn: asyncpg.Connection, q: str | None, limit: int, offset: int):
    return await user_repo.list_users(conn, q=q, limit=limit, offset=offset)


async def get_user(conn: asyncpg.Connection, actor: Actor, user_id: int) -> asyncpg.Record:
    # 本人 or 管理者のみ。他人の場合、存在有無も教えないよう 404 を返す。
    if actor.id != user_id and not actor.is_admin:
        raise AppError(ErrorCode.USER_NOT_FOUND)
    user = await user_repo.get_by_id(conn, user_id)
    if user is None:
        raise AppError(ErrorCode.USER_NOT_FOUND)
    return user


async def update_self(conn: asyncpg.Connection, actor: Actor, data: UserUpdateSelf) -> asyncpg.Record:
    # exclude_unset=True: リクエストに含まれていた項目だけ取り出す（PATCH の基本）
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    user = await user_repo.update(conn, actor.id, fields)
    if user is None:
        raise AppError(ErrorCode.USER_NOT_FOUND)
    return user


async def update_by_admin(
    conn: asyncpg.Connection, actor: Actor, user_id: int, data: UserUpdateByAdmin
) -> asyncpg.Record:
    fields = data.model_dump(exclude_unset=True, exclude_none=True)
    if user_id == actor.id and (fields.get("role") == "user" or fields.get("is_active") is False):
        # 自分自身の管理者権限を外す/無効化すると、管理者が誰もいなくなる恐れがある
        raise AppError(ErrorCode.PERMISSION_DENIED, "自分自身の権限変更・無効化はできません。")
    async with conn.transaction():
        user = await user_repo.update(conn, user_id, fields)
        if user is None:
            raise AppError(ErrorCode.USER_NOT_FOUND)
        if fields.get("is_active") is False:
            await token_repo.revoke_all_for_user(conn, user_id)  # 無効化したら即ログアウトさせる
        await audit_repo.write(conn, action="admin.user_updated", user_id=actor.id, target_type="user",
                               target_id=user_id, ip_address=actor.ip, detail=fields)
    return user


async def delete_user(conn: asyncpg.Connection, actor: Actor, user_id: int) -> None:
    if user_id == actor.id:
        raise AppError(ErrorCode.PERMISSION_DENIED, "自分自身は削除できません。")
    async with conn.transaction():
        if not await user_repo.delete(conn, user_id):
            raise AppError(ErrorCode.USER_NOT_FOUND)
        await audit_repo.write(conn, action="admin.user_deleted", user_id=actor.id, target_type="user",
                               target_id=user_id, ip_address=actor.ip)
