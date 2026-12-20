"""タスク・コメントのビジネスロジック。"""
import asyncpg

from app.core.actor import Actor
from app.core.errors import AppError, ErrorCode
from app.repositories import project_repo, task_repo
from app.schemas.task import TaskCreate, TaskUpdate
from app.services.project_service import require_member


async def _ensure_assignee_is_member(conn: asyncpg.Connection, project_id: int, assignee_id: int | None) -> None:
    if assignee_id is None:
        return
    if await project_repo.get_member_role(conn, project_id, assignee_id) is None:
        raise AppError(
            ErrorCode.TASK_ASSIGNEE_NOT_MEMBER,
            details=[{"field": "assignee_id", "message": "プロジェクトのメンバーを指定してください。"}],
        )


async def _get_task_for_member(conn: asyncpg.Connection, actor: Actor, task_id: int) -> asyncpg.Record:
    row = await task_repo.get_with_member_role(conn, task_id, actor.id)
    if row is None or row["my_role"] is None:
        # 存在しない or 見る権限がない → どちらも 404（存在を漏らさない）
        raise AppError(ErrorCode.TASK_NOT_FOUND)
    return row


async def list_tasks(conn: asyncpg.Connection, actor: Actor, project_id: int, **filters):
    await require_member(conn, actor, project_id)
    return await task_repo.list_tasks(conn, project_id, **filters)


async def create_task(conn: asyncpg.Connection, actor: Actor, project_id: int, data: TaskCreate):
    await require_member(conn, actor, project_id)
    await _ensure_assignee_is_member(conn, project_id, data.assignee_id)
    task_id = await task_repo.create(conn, project_id, actor.id, data.model_dump())
    return await task_repo.get(conn, task_id)


async def get_task(conn: asyncpg.Connection, actor: Actor, task_id: int):
    return await _get_task_for_member(conn, actor, task_id)


async def update_task(conn: asyncpg.Connection, actor: Actor, task_id: int, data: TaskUpdate):
    task = await _get_task_for_member(conn, actor, task_id)
    fields = data.model_dump(exclude_unset=True, exclude={"version"})
    # assignee_id / due_date は null（解除）を許す。それ以外の null は「変更なし」扱い。
    fields = {k: v for k, v in fields.items() if v is not None or k in ("assignee_id", "due_date")}
    if "assignee_id" in fields:
        await _ensure_assignee_is_member(conn, task["project_id"], fields["assignee_id"])
    if not await task_repo.update_with_version(conn, task_id, data.version, fields):
        raise AppError(
            ErrorCode.TASK_VERSION_CONFLICT,
            details=[{"current_version": task["version"], "sent_version": data.version}],
        )
    return await task_repo.get(conn, task_id)


async def delete_task(conn: asyncpg.Connection, actor: Actor, task_id: int) -> None:
    task = await _get_task_for_member(conn, actor, task_id)
    # 作成者本人 or プロジェクトオーナーだけが削除できる
    if task["created_by"] != actor.id and task["my_role"] != "owner":
        raise AppError(ErrorCode.PERMISSION_DENIED, "タスクを削除できるのは作成者かオーナーだけです。")
    await task_repo.delete(conn, task_id)


async def list_comments(conn: asyncpg.Connection, actor: Actor, task_id: int):
    await _get_task_for_member(conn, actor, task_id)
    return await task_repo.list_comments(conn, task_id)


async def create_comment(conn: asyncpg.Connection, actor: Actor, task_id: int, body: str):
    await _get_task_for_member(conn, actor, task_id)
    return await task_repo.create_comment(conn, task_id, actor.id, body)


async def delete_comment(conn: asyncpg.Connection, actor: Actor, comment_id: int) -> None:
    row = await task_repo.get_comment_with_member_role(conn, comment_id, actor.id)
    if row is None or row["my_role"] is None:
        raise AppError(ErrorCode.COMMENT_NOT_FOUND)
    if row["author_id"] != actor.id and row["my_role"] != "owner":
        raise AppError(ErrorCode.PERMISSION_DENIED, "コメントを削除できるのは投稿者かオーナーだけです。")
    await task_repo.delete_comment(conn, comment_id)
