"""
障害マスクの業務ロジック（工事・計画停止の間、対象設備のアラームを画面に上げない）。

  対象の指定 (scope)   : area（エリア全体） / site（局舎） / node / link
  種別・重要度の絞り込み : alarm_types / severities（省略 = すべて）
  期間                : starts_at 〜 ends_at（時間が過ぎれば自動で効かなくなる。定期処理は不要）
"""
from datetime import datetime, timezone

import asyncpg

from app.core.errors import AppError, ErrorCode
from app.models.actor import Actor
from app.models.mask import Mask, MaskPreview
from app.repositories import alarm_repository, mask_repository
from app.schemas.mask import MAX_DURATION, MaskIn, MaskUpdate
from app.services import audit


async def list_masks(conn: asyncpg.Connection, status: str, limit: int) -> list[Mask]:
    return await mask_repository.list_by_status(conn, status, limit)


async def get_mask(conn: asyncpg.Connection, mask_id: int) -> Mask:
    mask = await mask_repository.find_by_id(conn, mask_id)
    if mask is None:
        raise AppError(ErrorCode.MASK_NOT_FOUND)
    return mask


async def _validate_and_insert(conn: asyncpg.Connection, actor: Actor, data: MaskIn) -> int:
    if not await mask_repository.scope_exists(conn, data.scope_type, data.scope_id):
        raise AppError(ErrorCode.MASK_SCOPE_NOT_FOUND, details=[{"scope_type": data.scope_type, "scope_id": data.scope_id}])
    if data.alarm_types:
        unknown = sorted(set(data.alarm_types) - await alarm_repository.known_type_codes(conn, data.alarm_types))
        if unknown:
            raise AppError(ErrorCode.ALARM_TYPE_UNKNOWN, details=[{"alarm_types": unknown}])
    return await mask_repository.insert(
        conn, name=data.name, scope_type=data.scope_type, scope_id=data.scope_id, alarm_types=data.alarm_types,
        severities=data.severities, starts_at=data.starts_at, ends_at=data.ends_at, reason=data.reason,
        ticket_no=data.ticket_no, created_by=actor.id)


async def preview(conn: asyncpg.Connection, actor: Actor, data: MaskIn) -> MaskPreview:
    """
    「仮に登録したら」をそのまま DB で計算し、最後にロールバックして何も残さない（ドライラン）。
    同じ判定ロジック（matching_mask 関数）を使うので、プレビューと本番の結果が食い違わない。
    """
    tx = conn.transaction()
    await tx.start()
    try:
        mask_id = await _validate_and_insert(conn, actor, data)
        alarms = await mask_repository.list_matching_alarms(conn, mask_id, data.starts_at or datetime.now(timezone.utc))
        nodes = await mask_repository.count_nodes_in_scope(conn, data.scope_type, data.scope_id)
        links = await mask_repository.count_links_in_scope(conn, data.scope_type, data.scope_id)
    finally:
        await tx.rollback()  # ← ここがポイント。登録したマスクは消える
    return MaskPreview(affected_nodes=nodes, affected_links=links, active_alarms_to_mask=len(alarms), sample_alarms=alarms[:20])


async def create_mask(conn: asyncpg.Connection, actor: Actor, data: MaskIn) -> Mask:
    async with conn.transaction():
        mask_id = await _validate_and_insert(conn, actor, data)
        await audit.record(conn, actor, "mask.created", target_type="mask", target_id=mask_id,
                           detail={"scope": f"{data.scope_type}:{data.scope_id}", "ends_at": data.ends_at.isoformat()})
    return await get_mask(conn, mask_id)


async def update_mask(conn: asyncpg.Connection, actor: Actor, mask_id: int, data: MaskUpdate) -> Mask:
    current = await get_mask(conn, mask_id)
    if current.status in ("ended", "cancelled"):
        raise AppError(ErrorCode.MASK_ALREADY_ENDED)
    if data.ends_at is not None:
        if data.ends_at <= max(current.starts_at, datetime.now(timezone.utc)):
            raise AppError(ErrorCode.VALIDATION_ERROR, "ends_at は現在時刻・開始時刻より後にしてください。")
        if data.ends_at - current.starts_at > MAX_DURATION:
            raise AppError(ErrorCode.VALIDATION_ERROR, "マスク期間は最長 14 日です。")
    await mask_repository.update(conn, mask_id, ends_at=data.ends_at, reason=data.reason)
    await audit.record(conn, actor, "mask.updated", target_type="mask", target_id=mask_id,
                       detail=data.model_dump(mode="json", exclude_none=True))
    return await get_mask(conn, mask_id)


async def cancel_mask(conn: asyncpg.Connection, actor: Actor, mask_id: int) -> Mask:
    if not await mask_repository.cancel(conn, mask_id):
        await get_mask(conn, mask_id)  # 存在しなければ 404
        raise AppError(ErrorCode.MASK_ALREADY_ENDED)
    await audit.record(conn, actor, "mask.cancelled", target_type="mask", target_id=mask_id)
    return await get_mask(conn, mask_id)
