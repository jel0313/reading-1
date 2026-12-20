"""プロジェクト API。"""
from typing import Annotated

from fastapi import APIRouter, Path, Query, status

from app.api.deps import Conn, CurrentActor
from app.schemas.common import Page, error_responses
from app.schemas.project import MemberAdd, MemberOut, ProjectCreate, ProjectOut, ProjectStats, ProjectUpdate
from app.services import project_service

router = APIRouter(prefix="/api/projects", tags=["projects"])

# パスパラメータにも制約を付けられる（0 や負数は 422）
ProjectId = Annotated[int, Path(ge=1)]


@router.get("", response_model=Page[ProjectOut], responses=error_responses(401))
async def list_projects(
    actor: CurrentActor,
    conn: Conn,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await project_service.list_projects(conn, actor, limit, offset)
    return Page(items=[dict(r) for r in rows], total=total, limit=limit, offset=offset)


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED, responses=error_responses(401, 422))
async def create_project(data: ProjectCreate, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await project_service.create_project(conn, actor, data))


@router.get("/{project_id}", response_model=ProjectOut, responses=error_responses(401, 404))
async def get_project(project_id: ProjectId, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await project_service.get_project(conn, actor, project_id))


@router.patch("/{project_id}", response_model=ProjectOut, responses=error_responses(401, 403, 404, 422))
async def update_project(project_id: ProjectId, data: ProjectUpdate, actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await project_service.update_project(conn, actor, project_id, data))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(401, 403, 404))
async def delete_project(project_id: ProjectId, actor: CurrentActor, conn: Conn):
    await project_service.delete_project(conn, actor, project_id)


@router.get("/{project_id}/stats", response_model=ProjectStats, responses=error_responses(401, 404))
async def project_stats(project_id: ProjectId, actor: CurrentActor, conn: Conn):
    return dict(await project_service.get_stats(conn, actor, project_id))


@router.get("/{project_id}/members", response_model=list[MemberOut], responses=error_responses(401, 404))
async def list_members(project_id: ProjectId, actor: CurrentActor, conn: Conn):
    return [dict(r) for r in await project_service.list_members(conn, actor, project_id)]


@router.post(
    "/{project_id}/members",
    response_model=list[MemberOut],
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 403, 404, 409),
)
async def add_member(project_id: ProjectId, data: MemberAdd, actor: CurrentActor, conn: Conn):
    return [dict(r) for r in await project_service.add_member(conn, actor, project_id, data.email)]


@router.delete(
    "/{project_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=error_responses(401, 403, 404, 409),
)
async def remove_member(project_id: ProjectId, user_id: Annotated[int, Path(ge=1)], actor: CurrentActor, conn: Conn):
    await project_service.remove_member(conn, actor, project_id, user_id)
