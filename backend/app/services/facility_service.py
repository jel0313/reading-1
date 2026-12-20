"""エリア・局舎の業務ロジック。DB の制約違反を、意味の分かるエラーコードに翻訳する。"""
import asyncpg

from app.core.errors import AppError, ErrorCode
from app.models.actor import Actor
from app.models.facility import Area, Site
from app.repositories import area_repository, site_repository
from app.schemas.facility import AreaIn, AreaUpdate, SiteIn, SiteUpdate
from app.services import audit


# ---------------------------------------------------------------- エリア
async def list_areas(conn: asyncpg.Connection) -> list[Area]:
    return await area_repository.list_all(conn)


async def get_area(conn: asyncpg.Connection, area_id: int) -> Area:
    area = await area_repository.find_by_id(conn, area_id)
    if area is None:
        raise AppError(ErrorCode.AREA_NOT_FOUND)
    return area


async def create_area(conn: asyncpg.Connection, actor: Actor, data: AreaIn) -> Area:
    try:
        area_id = await area_repository.insert(conn, data.code, data.name)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.DUPLICATE_CODE, details=[{"field": "code", "value": data.code}])
    await audit.record(conn, actor, "area.created", target_type="area", target_id=area_id)
    return await get_area(conn, area_id)


async def update_area(conn: asyncpg.Connection, area_id: int, data: AreaUpdate) -> Area:
    if not await area_repository.update_name(conn, area_id, data.name):
        raise AppError(ErrorCode.AREA_NOT_FOUND)
    return await get_area(conn, area_id)


async def delete_area(conn: asyncpg.Connection, actor: Actor, area_id: int) -> None:
    try:
        deleted = await area_repository.delete(conn, area_id)
    except asyncpg.ForeignKeyViolationError:  # sites.area_id が ON DELETE RESTRICT なので DB が拒否する
        raise AppError(ErrorCode.AREA_HAS_SITES)
    if not deleted:
        raise AppError(ErrorCode.AREA_NOT_FOUND)
    await audit.record(conn, actor, "area.deleted", target_type="area", target_id=area_id)


# ---------------------------------------------------------------- 局舎
async def list_sites(conn: asyncpg.Connection, *, area_id: int | None, site_type: str | None, q: str | None,
                     limit: int, offset: int) -> tuple[list[Site], int]:
    return await site_repository.list_page(conn, area_id=area_id, site_type=site_type, q=q, limit=limit, offset=offset)


async def get_site(conn: asyncpg.Connection, site_id: int) -> Site:
    site = await site_repository.find_by_id(conn, site_id)
    if site is None:
        raise AppError(ErrorCode.SITE_NOT_FOUND)
    return site


async def create_site(conn: asyncpg.Connection, actor: Actor, data: SiteIn) -> Site:
    try:
        site_id = await site_repository.insert(conn, data.model_dump())
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.DUPLICATE_CODE, details=[{"field": "code", "value": data.code}])
    except asyncpg.ForeignKeyViolationError:
        raise AppError(ErrorCode.AREA_NOT_FOUND, details=[{"field": "area_id", "value": data.area_id}])
    await audit.record(conn, actor, "site.created", target_type="site", target_id=site_id)
    return await get_site(conn, site_id)


async def update_site(conn: asyncpg.Connection, site_id: int, data: SiteUpdate) -> Site:
    if not await site_repository.update(conn, site_id, data.model_dump(exclude_unset=True)):
        raise AppError(ErrorCode.SITE_NOT_FOUND)
    return await get_site(conn, site_id)


async def delete_site(conn: asyncpg.Connection, actor: Actor, site_id: int) -> None:
    try:
        deleted = await site_repository.delete(conn, site_id)
    except asyncpg.ForeignKeyViolationError:
        raise AppError(ErrorCode.SITE_HAS_NODES)
    if not deleted:
        raise AppError(ErrorCode.SITE_NOT_FOUND)
    await audit.record(conn, actor, "site.deleted", target_type="site", target_id=site_id)
