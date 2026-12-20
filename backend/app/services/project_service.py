"""
プロジェクトのビジネスロジック（リソースベースの認可）。

【403 と 404 の使い分け】
- メンバーでない人がプロジェクトを見ようとしたら 404 PROJECT_NOT_FOUND を返す。
  403 を返すと「そのIDのプロジェクトは存在する」ことが分かってしまうため（情報漏えい）。
- メンバーだがオーナーではない人が削除しようとしたら 403 PROJECT_OWNER_REQUIRED。
  （存在はもう知っているので隠す意味がない。理由を伝えた方が親切）
"""
import asyncpg

from app.core.actor import Actor
from app.core.errors import AppError, ErrorCode
from app.repositories import audit_repo, project_repo, user_repo
from app.schemas.project import ProjectCreate, ProjectUpdate


async def require_member(conn: asyncpg.Connection, actor: Actor, project_id: int) -> str:
    """メンバーなら役割（owner/member）を返す。メンバーでなければ 404。"""
    role = await project_repo.get_member_role(conn, project_id, actor.id)
    if role is None:
        raise AppError(ErrorCode.PROJECT_NOT_FOUND)
    return role


async def require_owner(conn: asyncpg.Connection, actor: Actor, project_id: int) -> None:
    role = await require_member(conn, actor, project_id)
    if role != "owner":
        raise AppError(ErrorCode.PROJECT_OWNER_REQUIRED)


async def list_projects(conn: asyncpg.Connection, actor: Actor, limit: int, offset: int):
    return await project_repo.list_for_user(conn, actor.id, limit=limit, offset=offset)


async def get_project(conn: asyncpg.Connection, actor: Actor, project_id: int) -> asyncpg.Record:
    row = await project_repo.get_for_user(conn, project_id, actor.id)
    if row is None:
        raise AppError(ErrorCode.PROJECT_NOT_FOUND)
    return row


async def create_project(conn: asyncpg.Connection, actor: Actor, data: ProjectCreate) -> asyncpg.Record:
    # プロジェクト作成とオーナー登録は必ずセット → トランザクション
    async with conn.transaction():
        project_id = await project_repo.create(
            conn, name=data.name, description=data.description, owner_id=actor.id
        )
        await project_repo.add_member(conn, project_id, actor.id, role="owner")
        await audit_repo.write(conn, action="project.created", user_id=actor.id, target_type="project",
                               target_id=project_id, ip_address=actor.ip)
    return await get_project(conn, actor, project_id)


async def update_project(
    conn: asyncpg.Connection, actor: Actor, project_id: int, data: ProjectUpdate
) -> asyncpg.Record:
    await require_owner(conn, actor, project_id)
    await project_repo.update(conn, project_id, data.model_dump(exclude_unset=True, exclude_none=True))
    return await get_project(conn, actor, project_id)


async def delete_project(conn: asyncpg.Connection, actor: Actor, project_id: int) -> None:
    await require_owner(conn, actor, project_id)
    async with conn.transaction():
        await project_repo.delete(conn, project_id)
        await audit_repo.write(conn, action="project.deleted", user_id=actor.id, target_type="project",
                               target_id=project_id, ip_address=actor.ip)


async def list_members(conn: asyncpg.Connection, actor: Actor, project_id: int):
    await require_member(conn, actor, project_id)
    return await project_repo.list_members(conn, project_id)


async def add_member(conn: asyncpg.Connection, actor: Actor, project_id: int, email: str):
    await require_owner(conn, actor, project_id)
    user = await user_repo.get_by_email(conn, email)
    if user is None or not user["is_active"]:
        raise AppError(ErrorCode.USER_NOT_FOUND)
    try:
        await project_repo.add_member(conn, project_id, user["id"])
    except asyncpg.UniqueViolationError:  # 主キー (project_id, user_id) の重複
        raise AppError(ErrorCode.PROJECT_MEMBER_ALREADY_EXISTS)
    return await project_repo.list_members(conn, project_id)


async def remove_member(conn: asyncpg.Connection, actor: Actor, project_id: int, user_id: int) -> None:
    role = await require_member(conn, actor, project_id)
    # オーナーは誰でも外せる / メンバーは自分自身だけ外せる（＝退出）
    if role != "owner" and user_id != actor.id:
        raise AppError(ErrorCode.PROJECT_OWNER_REQUIRED)
    target_role = await project_repo.get_member_role(conn, project_id, user_id)
    if target_role is None:
        raise AppError(ErrorCode.USER_NOT_FOUND)
    if target_role == "owner":
        raise AppError(ErrorCode.PROJECT_OWNER_CANNOT_LEAVE)
    await project_repo.remove_member(conn, project_id, user_id)


async def get_stats(conn: asyncpg.Connection, actor: Actor, project_id: int):
    await require_member(conn, actor, project_id)
    return await project_repo.stats(conn, project_id)
