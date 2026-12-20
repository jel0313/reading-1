"""タスク・コメント API。"""
from typing import Annotated

from fastapi import APIRouter, Path, Query, status

from app.api.deps import Conn, CurrentActor
from app.schemas.common import Page, error_responses
from app.schemas.task import CommentCreate, CommentOut, TaskCreate, TaskOut, TaskSort, TaskStatus, TaskUpdate
from app.services import task_service

router = APIRouter(tags=["tasks"])

Id = Annotated[int, Path(ge=1)]


@router.get("/api/projects/{project_id}/tasks", response_model=Page[TaskOut], responses=error_responses(401, 404))
async def list_tasks(
    project_id: Id,
    actor: CurrentActor,
    conn: Conn,
    status_: Annotated[TaskStatus | None, Query(alias="status")] = None,
    assignee_id: Annotated[int | None, Query(ge=1)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    sort: TaskSort = "-created_at",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await task_service.list_tasks(
        conn, actor, project_id,
        status=status_, assignee_id=assignee_id, q=q, sort=sort, limit=limit, offset=offset,
    )
    return Page(items=[dict(r) for r in rows], total=total, limit=limit, offset=offset)


@router.post(
    "/api/projects/{project_id}/tasks",
    response_model=TaskOut,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 422),
)
async def create_task(project_id: Id, data: TaskCreate, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await task_service.create_task(conn, actor, project_id, data))


@router.get("/api/tasks/{task_id}", response_model=TaskOut, responses=error_responses(401, 404))
async def get_task(task_id: Id, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await task_service.get_task(conn, actor, task_id))


@router.patch("/api/tasks/{task_id}", response_model=TaskOut, responses=error_responses(401, 404, 409, 422))
async def update_task(task_id: Id, data: TaskUpdate, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await task_service.update_task(conn, actor, task_id, data))


@router.delete("/api/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(401, 403, 404))
async def delete_task(task_id: Id, actor: CurrentActor, conn: Conn):
    await task_service.delete_task(conn, actor, task_id)


@router.get("/api/tasks/{task_id}/comments", response_model=list[CommentOut], responses=error_responses(401, 404))
async def list_comments(task_id: Id, actor: CurrentActor, conn: Conn):
    return [dict(r) for r in await task_service.list_comments(conn, actor, task_id)]


@router.post(
    "/api/tasks/{task_id}/comments",
    response_model=CommentOut,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404, 422),
)
async def create_comment(task_id: Id, data: CommentCreate, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await task_service.create_comment(conn, actor, task_id, data.body))


@router.delete("/api/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(401, 403, 404))
async def delete_comment(comment_id: Id, actor: CurrentActor, conn: Conn):
    await task_service.delete_comment(conn, actor, comment_id)
