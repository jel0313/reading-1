"""
ノード・インターフェースの業務ロジック。

DB の制約違反（UNIQUE・外部キー）を、利用者に意味の分かるエラーコードへ翻訳するのもサービス層の仕事。
  hostname の重複 → HOSTNAME_ALREADY_EXISTS
  mgmt_ip の重複  → MGMT_IP_ALREADY_EXISTS
  存在しない site → SITE_NOT_FOUND
"""
import asyncpg

from app.core.errors import AppError, ErrorCode
from app.models.actor import Actor
from app.models.node import BulkItemResult, BulkResult, Interface, Node, NodeDetail
from app.repositories import interface_repository, link_repository, node_repository
from app.schemas.node import InterfaceIn, InterfaceUpdate, NodeIn, NodeUpdate
from app.services import audit


def translate_db_error(e: asyncpg.PostgresError) -> AppError:
    """制約の名前（constraint_name）を見て、どの項目の問題かを判断する。"""
    constraint = getattr(e, "constraint_name", "") or ""
    if isinstance(e, asyncpg.UniqueViolationError):
        if "hostname" in constraint:
            return AppError(ErrorCode.HOSTNAME_ALREADY_EXISTS)
        if "mgmt_ip" in constraint:
            return AppError(ErrorCode.MGMT_IP_ALREADY_EXISTS)
        if "interfaces_node_id_name" in constraint:
            return AppError(ErrorCode.INTERFACE_NAME_ALREADY_EXISTS)
    if isinstance(e, asyncpg.ForeignKeyViolationError) and "site" in constraint:
        return AppError(ErrorCode.SITE_NOT_FOUND)
    return AppError(ErrorCode.CONFLICT)


# ---------------------------------------------------------------- 参照
async def list_nodes(conn: asyncpg.Connection, **filters) -> tuple[list[Node], int]:
    return await node_repository.list_page(conn, **filters)


async def get_node(conn: asyncpg.Connection, node_id: int) -> Node:
    node = await node_repository.find_by_id(conn, node_id)
    if node is None:
        raise AppError(ErrorCode.NODE_NOT_FOUND)
    return node


async def get_detail(conn: asyncpg.Connection, node_id: int) -> NodeDetail:
    """ノード + インターフェース一覧 + 最新の KPI。"""
    node = await get_node(conn, node_id)
    return NodeDetail(**vars(node), interfaces=await interface_repository.list_by_node(conn, node_id),
                      latest_kpi=await node_repository.latest_kpi(conn, node_id))


# ---------------------------------------------------------------- 登録・更新・削除
async def _insert_node(conn: asyncpg.Connection, data: NodeIn) -> int:
    """ノードとインターフェースを登録（呼び出し側のトランザクション内で使う）。"""
    node_id = await node_repository.insert(conn, data.model_dump(exclude={"interfaces"}))
    for i in data.interfaces:
        await interface_repository.insert(conn, node_id, i.model_dump())
    return node_id


async def create_node(conn: asyncpg.Connection, actor: Actor, data: NodeIn) -> NodeDetail:
    try:
        async with conn.transaction():
            node_id = await _insert_node(conn, data)
            await audit.record(conn, actor, "node.created", target_type="node", target_id=node_id,
                               detail={"hostname": data.hostname})
    except (asyncpg.UniqueViolationError, asyncpg.ForeignKeyViolationError) as e:
        raise translate_db_error(e)
    return await get_detail(conn, node_id)


async def bulk_create(conn: asyncpg.Connection, actor: Actor, items: list[NodeIn], atomic: bool) -> BulkResult:
    """
    一括登録の 2 つのモード:
      atomic=false（既定）: 1 件ずつ SAVEPOINT（入れ子トランザクション）で登録。失敗した行だけ取り消し、他は登録する
                            → 207 Multi-Status で「行ごとの結果」を返す
      atomic=true          : 1 件でも失敗したら全部取り消す（全部成功 or 全部失敗）
    """
    results: list[BulkItemResult] = []
    created = 0
    async with conn.transaction():
        for idx, item in enumerate(items):
            try:
                async with conn.transaction():  # トランザクションの中でもう一度 → SAVEPOINT になる
                    node_id = await _insert_node(conn, item)
                results.append(BulkItemResult(index=idx, status=201, id=node_id, hostname=item.hostname))
                created += 1
            except (asyncpg.UniqueViolationError, asyncpg.ForeignKeyViolationError) as e:
                err = translate_db_error(e)
                results.append(BulkItemResult(index=idx, status=err.status_code, hostname=item.hostname,
                                              error={"code": err.code.value, "message": err.message}))
        if atomic and created != len(items):
            # 外側のトランザクションごとロールバックさせる
            raise AppError(ErrorCode.VALIDATION_ERROR, "一括登録に失敗した行があるため、すべて取り消しました。",
                           details=[{k: v for k, v in vars(r).items() if v is not None} for r in results if r.status != 201])
        await audit.record(conn, actor, "node.bulk_created", detail={"created": created, "total": len(items)})
    return BulkResult(created=created, failed=len(items) - created, results=results)


async def update_node(conn: asyncpg.Connection, actor: Actor, node_id: int, expected_version: int, data: NodeUpdate) -> NodeDetail:
    fields = data.model_dump(exclude_unset=True)
    fields = {k: v for k, v in fields.items() if v is not None or k == "serial_number"}
    try:
        async with conn.transaction():
            if not await node_repository.update_if_version(conn, node_id, expected_version, fields):
                current = await get_node(conn, node_id)          # 存在しなければ 404
                raise AppError(ErrorCode.PRECONDITION_FAILED, details=[{"current_etag": f'"v{current.version}"'}])
            await audit.record(conn, actor, "node.updated", target_type="node", target_id=node_id,
                               detail={k: str(v) for k, v in fields.items()})
    except (asyncpg.UniqueViolationError, asyncpg.ForeignKeyViolationError) as e:
        raise translate_db_error(e)
    return await get_detail(conn, node_id)


async def delete_node(conn: asyncpg.Connection, actor: Actor, node_id: int) -> None:
    try:
        async with conn.transaction():
            if not await node_repository.delete(conn, node_id):
                raise AppError(ErrorCode.NODE_NOT_FOUND)
            await audit.record(conn, actor, "node.deleted", target_type="node", target_id=node_id)
    except asyncpg.ForeignKeyViolationError:
        # ノード削除 → interfaces は CASCADE で消えようとする → links が interfaces を RESTRICT で参照 → 拒否
        raise AppError(ErrorCode.NODE_HAS_LINKS)


# ---------------------------------------------------------------- インターフェース
async def list_interfaces(conn: asyncpg.Connection, node_id: int) -> list[Interface]:
    await get_node(conn, node_id)          # ノードがなければ 404
    return await interface_repository.list_by_node(conn, node_id)


async def get_interface(conn: asyncpg.Connection, interface_id: int) -> Interface:
    itf = await interface_repository.find_by_id(conn, interface_id)
    if itf is None:
        raise AppError(ErrorCode.INTERFACE_NOT_FOUND)
    return itf


async def add_interface(conn: asyncpg.Connection, node_id: int, data: InterfaceIn) -> Interface:
    await get_node(conn, node_id)
    try:
        interface_id = await interface_repository.insert(conn, node_id, data.model_dump())
    except asyncpg.UniqueViolationError as e:
        raise translate_db_error(e)
    return await get_interface(conn, interface_id)


async def update_interface(conn: asyncpg.Connection, interface_id: int, data: InterfaceUpdate) -> Interface:
    current = await get_interface(conn, interface_id)
    if data.speed_mbps is not None and current.link_id:
        # リンクがつながっているなら、そのリンクの容量より遅くはできない
        cap = await link_repository.capacity(conn, current.link_id)
        if cap is not None and data.speed_mbps < cap:
            raise AppError(ErrorCode.INTERFACE_SPEED_TOO_LOW, details=[{"link_capacity_mbps": cap}])
    await interface_repository.update(conn, interface_id, speed_mbps=data.speed_mbps, description=data.description)
    return await get_interface(conn, interface_id)


async def delete_interface(conn: asyncpg.Connection, interface_id: int) -> None:
    try:
        deleted = await interface_repository.delete(conn, interface_id)
    except asyncpg.ForeignKeyViolationError:
        raise AppError(ErrorCode.INTERFACE_IN_USE)
    if not deleted:
        raise AppError(ErrorCode.INTERFACE_NOT_FOUND)
