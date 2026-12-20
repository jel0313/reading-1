"""
リンク（ノード間の接続）の業務ロジック。

リンク登録時の検証（どれもエラーコードを分けて返す）:
  ① 両端のインターフェースが存在するか            → 404 INTERFACE_NOT_FOUND
  ② 同じノード同士ではないか                      → 422 VALIDATION_ERROR
  ③ リンク種別とノード種別の組み合わせが正しいか  → 422 LINK_TYPE_NOT_ALLOWED（許可される組み合わせを details で返す）
     例) fronthaul は RU(a) → DU(z) だけ。gNB → AMF を fronthaul では登録できない
  ④ 容量がインターフェース速度以下か              → 422 LINK_CAPACITY_EXCEEDS_INTERFACE
  ⑤ インターフェースが他のリンクで使われていないか → 409 INTERFACE_IN_USE（DB のトリガーが判定）
"""
import asyncpg

from app.core.errors import AppError, ErrorCode
from app.models.actor import Actor
from app.models.link import Link, LinkTypeRule
from app.repositories import link_repository
from app.schemas.link import LinkIn, LinkUpdate
from app.services import audit


async def list_rules(conn: asyncpg.Connection) -> list[LinkTypeRule]:
    return await link_repository.list_rules(conn)


async def list_links(conn: asyncpg.Connection, **filters) -> tuple[list[Link], int]:
    return await link_repository.list_page(conn, **filters)


async def get_link(conn: asyncpg.Connection, link_id: int) -> Link:
    link = await link_repository.find_by_id(conn, link_id)
    if link is None:
        raise AppError(ErrorCode.LINK_NOT_FOUND)
    return link


async def create_link(conn: asyncpg.Connection, actor: Actor, data: LinkIn) -> Link:
    async with conn.transaction():
        ends = await link_repository.find_ends(conn, [data.a_interface_id, data.z_interface_id])
        missing = [i for i in (data.a_interface_id, data.z_interface_id) if i not in ends]
        if missing:
            raise AppError(ErrorCode.INTERFACE_NOT_FOUND, details=[{"interface_id": i} for i in missing])
        a, z = ends[data.a_interface_id], ends[data.z_interface_id]
        if a.node_id == z.node_id:
            raise AppError(ErrorCode.VALIDATION_ERROR, "同じノードどうしはリンクで接続できません。")
        if not await link_repository.is_allowed(conn, data.link_type, a.node_type, z.node_type):
            rule = (await link_repository.list_rules(conn, data.link_type))[0]
            raise AppError(ErrorCode.LINK_TYPE_NOT_ALLOWED, details=[{
                "link_type": data.link_type, "given": f"{a.node_type} → {z.node_type}",
                "allowed_a": sorted(rule.a_node_types), "allowed_z": sorted(rule.z_node_types)}])
        max_speed = min(a.speed_mbps, z.speed_mbps)
        capacity = data.capacity_mbps or max_speed
        if capacity > max_speed:
            raise AppError(ErrorCode.LINK_CAPACITY_EXCEEDS_INTERFACE, details=[{"capacity_mbps": capacity, "max_mbps": max_speed}])
        try:
            link_id = await link_repository.insert(
                conn, name=data.name or f"{a.hostname}:{a.name}--{z.hostname}:{z.name}", link_type=data.link_type,
                a=a, z=z, capacity_mbps=capacity, admin_state=data.admin_state, redundancy_group=data.redundancy_group,
                description=data.description)
        except asyncpg.UniqueViolationError as e:
            if e.constraint_name == "links_interface_in_use":   # トリガーが投げたエラー
                raise AppError(ErrorCode.INTERFACE_IN_USE)
            raise AppError(ErrorCode.LINK_NAME_ALREADY_EXISTS)
        except asyncpg.CheckViolationError:
            raise AppError(ErrorCode.VALIDATION_ERROR, "両端に同じインターフェースは指定できません。")
        await audit.record(conn, actor, "link.created", target_type="link", target_id=link_id)
    return await get_link(conn, link_id)


async def update_link(conn: asyncpg.Connection, actor: Actor, link_id: int, expected_version: int, data: LinkUpdate) -> Link:
    fields = data.model_dump(exclude_unset=True)
    if "capacity_mbps" in fields:
        max_speed = await link_repository.max_capacity(conn, link_id)
        if max_speed is not None and fields["capacity_mbps"] > max_speed:
            raise AppError(ErrorCode.LINK_CAPACITY_EXCEEDS_INTERFACE, details=[{"max_mbps": max_speed}])
    try:
        updated = await link_repository.update_if_version(conn, link_id, expected_version, fields)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.LINK_NAME_ALREADY_EXISTS)
    if not updated:
        current = await get_link(conn, link_id)  # 存在しなければ 404
        raise AppError(ErrorCode.PRECONDITION_FAILED, details=[{"current_etag": f'"v{current.version}"'}])
    await audit.record(conn, actor, "link.updated", target_type="link", target_id=link_id, detail=fields)
    return await get_link(conn, link_id)


async def delete_link(conn: asyncpg.Connection, actor: Actor, link_id: int) -> None:
    if not await link_repository.delete(conn, link_id):
        raise AppError(ErrorCode.LINK_NOT_FOUND)
    await audit.record(conn, actor, "link.deleted", target_type="link", target_id=link_id)
