"""
ノードの業務ロジック。

DB の制約違反（UNIQUE・外部キー）を、利用者に意味の分かるエラーコードへ翻訳するのもサービス層の仕事。
  hostname の重複 → HOSTNAME_ALREADY_EXISTS
  mgmt_ip の重複  → MGMT_IP_ALREADY_EXISTS
  存在しない site → SITE_NOT_FOUND
"""
import asyncpg

from app.api.deps import Actor
from app.core.errors import AppError, ErrorCode
from app.infra.audit import audit
from app.modules.nodes import repo
from app.modules.nodes.schemas import InterfaceIn, InterfaceUpdate, NodeIn, NodeUpdate


def translate_db_error(e: asyncpg.PostgresError) -> AppError:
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


async def get_node(conn: asyncpg.Connection, node_id: int) -> dict:
    node = await repo.get(conn, node_id)
    if node is None:
        raise AppError(ErrorCode.NODE_NOT_FOUND)
    return node


async def get_detail(conn: asyncpg.Connection, node_id: int) -> dict:
    node = await get_node(conn, node_id)
    return {**node, "interfaces": await repo.list_interfaces(conn, node_id), "latest_kpi": await repo.latest_kpi(conn, node_id)}


async def _insert_node(conn: asyncpg.Connection, data: NodeIn) -> int:
    """ノードとインターフェースを登録（呼び出し側のトランザクション内で使う）。"""
    node_id = await repo.insert(conn, data.model_dump(exclude={"interfaces"}))
    for i in data.interfaces:
        await repo.insert_interface(conn, node_id, i.model_dump())
    return node_id


async def create_node(conn: asyncpg.Connection, actor: Actor, data: NodeIn) -> dict:
    try:
        async with conn.transaction():
            node_id = await _insert_node(conn, data)
            await audit(conn, "node.created", actor_id=actor.id, target_type="node", target_id=node_id,
                        detail={"hostname": data.hostname}, ip=actor.ip)
    except asyncpg.PostgresError as e:
        if isinstance(e, (asyncpg.UniqueViolationError, asyncpg.ForeignKeyViolationError)):
            raise translate_db_error(e)
        raise
    return await get_detail(conn, node_id)


async def bulk_create(conn: asyncpg.Connection, actor: Actor, items: list[NodeIn], atomic: bool) -> dict:
    """
    一括登録の 2 つのモード:
      atomic=false（既定）: 1 件ずつ SAVEPOINT（入れ子トランザクション）で登録。失敗した行だけ取り消し、他は登録する
                            → 207 Multi-Status で「行ごとの結果」を返す
      atomic=true          : 1 件でも失敗したら全部取り消す（全部成功 or 全部失敗）
    """
    results, created = [], 0
    async with conn.transaction():
        for idx, item in enumerate(items):
            try:
                async with conn.transaction():  # トランザクションの中でもう一度 → SAVEPOINT になる
                    node_id = await _insert_node(conn, item)
                results.append({"index": idx, "status": 201, "id": node_id, "hostname": item.hostname})
                created += 1
            except (asyncpg.UniqueViolationError, asyncpg.ForeignKeyViolationError) as e:
                err = translate_db_error(e)
                results.append({"index": idx, "status": err.status_code, "hostname": item.hostname,
                                "error": {"code": err.code.value, "message": err.message}})
        if atomic and created != len(items):
            # 外側のトランザクションごとロールバックさせる
            raise AppError(ErrorCode.VALIDATION_ERROR, "一括登録に失敗した行があるため、すべて取り消しました。",
                           details=[r for r in results if r["status"] != 201])
        await audit(conn, "node.bulk_created", actor_id=actor.id, detail={"created": created, "total": len(items)}, ip=actor.ip)
    return {"created": created, "failed": len(items) - created, "results": results}


async def update_node(conn: asyncpg.Connection, actor: Actor, node_id: int, expected_version: int, data: NodeUpdate) -> dict:
    fields = data.model_dump(exclude_unset=True)
    fields = {k: v for k, v in fields.items() if v is not None or k == "serial_number"}
    try:
        async with conn.transaction():
            if not await repo.update_if_version(conn, node_id, expected_version, fields):
                current = await repo.get(conn, node_id)
                if current is None:
                    raise AppError(ErrorCode.NODE_NOT_FOUND)
                raise AppError(ErrorCode.PRECONDITION_FAILED, details=[{"current_etag": f'"v{current["version"]}"'}])
            await audit(conn, "node.updated", actor_id=actor.id, target_type="node", target_id=node_id,
                        detail={k: str(v) for k, v in fields.items()}, ip=actor.ip)
    except (asyncpg.UniqueViolationError, asyncpg.ForeignKeyViolationError) as e:
        raise translate_db_error(e)
    return await get_detail(conn, node_id)


async def delete_node(conn: asyncpg.Connection, actor: Actor, node_id: int) -> None:
    try:
        async with conn.transaction():
            if not await repo.delete(conn, node_id):
                raise AppError(ErrorCode.NODE_NOT_FOUND)
            await audit(conn, "node.deleted", actor_id=actor.id, target_type="node", target_id=node_id, ip=actor.ip)
    except asyncpg.ForeignKeyViolationError:
        # ノード削除 → interfaces は CASCADE で消えようとする → links が interfaces を RESTRICT で参照 → 拒否
        raise AppError(ErrorCode.NODE_HAS_LINKS)


# ---------------------------------------------------------------- インターフェース
async def add_interface(conn: asyncpg.Connection, actor: Actor, node_id: int, data: InterfaceIn) -> dict:
    await get_node(conn, node_id)
    try:
        iid = await repo.insert_interface(conn, node_id, data.model_dump())
    except asyncpg.UniqueViolationError as e:
        raise translate_db_error(e)
    return await repo.get_interface(conn, iid)


async def update_interface(conn: asyncpg.Connection, interface_id: int, data: InterfaceUpdate) -> dict:
    current = await repo.get_interface(conn, interface_id)
    if current is None:
        raise AppError(ErrorCode.INTERFACE_NOT_FOUND)
    if data.speed_mbps is not None and current["link_id"]:
        cap = await conn.fetchval("SELECT capacity_mbps FROM links WHERE id = $1", current["link_id"])
        if data.speed_mbps < cap:
            raise AppError(ErrorCode.INTERFACE_SPEED_TOO_LOW, details=[{"link_capacity_mbps": cap}])
    await conn.execute(
        "UPDATE interfaces SET speed_mbps = COALESCE($2, speed_mbps), description = COALESCE($3, description) WHERE id = $1",
        interface_id, data.speed_mbps, data.description)
    return await repo.get_interface(conn, interface_id)


async def delete_interface(conn: asyncpg.Connection, interface_id: int) -> None:
    try:
        result = await conn.execute("DELETE FROM interfaces WHERE id = $1", interface_id)
    except asyncpg.ForeignKeyViolationError:
        raise AppError(ErrorCode.INTERFACE_IN_USE)
    if result == "DELETE 0":
        raise AppError(ErrorCode.INTERFACE_NOT_FOUND)
