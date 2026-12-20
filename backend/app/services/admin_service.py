"""管理の業務ロジック: 利用者・API キー・しきい値・監査ログ。"""
import secrets

import asyncpg

from app.core import security
from app.core.errors import AppError, ErrorCode
from app.core.pagination import decode_cursor, encode_cursor, parse_dt
from app.models.actor import Actor
from app.models.audit_log import AuditLog
from app.models.telemetry import Threshold
from app.models.user import ApiKey, IssuedApiKey, User
from app.repositories import api_key_repository, audit_log_repository, refresh_token_repository, threshold_repository, user_repository
from app.schemas.admin import ApiKeyIn, ThresholdIn, UserIn, UserUpdate
from app.services import audit


# ---------------------------------------------------------------- 利用者
async def list_users(conn: asyncpg.Connection) -> list[User]:
    return await user_repository.list_all(conn)


async def create_user(conn: asyncpg.Connection, actor: Actor, data: UserIn) -> User:
    security.validate_password_policy(data.password, data.email)
    try:
        user = await user_repository.insert(conn, email=data.email, password_hash=security.hash_password(data.password),
                                            display_name=data.display_name, role=data.role)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.USER_EMAIL_ALREADY_EXISTS)
    await audit.record(conn, actor, "user.created", target_type="user", target_id=user.id, detail={"role": data.role})
    return user


async def update_user(conn: asyncpg.Connection, actor: Actor, user_id: int, data: UserUpdate) -> User:
    if user_id == actor.id and (data.role not in (None, "admin") or data.is_active is False):
        raise AppError(ErrorCode.PERMISSION_DENIED, "自分自身の権限変更・無効化はできません。")
    async with conn.transaction():
        user = await user_repository.update(conn, user_id, display_name=data.display_name, role=data.role,
                                            is_active=data.is_active)
        if user is None:
            raise AppError(ErrorCode.USER_NOT_FOUND)
        if data.is_active is False:  # 無効化したら即ログアウトさせる
            await refresh_token_repository.revoke_all_of_user(conn, user_id)
        await audit.record(conn, actor, "user.updated", target_type="user", target_id=user_id,
                           detail=data.model_dump(exclude_none=True))
    return user


# ---------------------------------------------------------------- API キー
async def list_api_keys(conn: asyncpg.Connection) -> list[ApiKey]:
    return await api_key_repository.list_all(conn)


async def issue_api_key(conn: asyncpg.Connection, actor: Actor, data: ApiKeyIn) -> IssuedApiKey:
    """形式は nk_<接頭辞>_<秘密>。接頭辞で行を探し、全体のハッシュを比べる（平文は保存しない）。"""
    prefix = secrets.token_hex(4)
    raw = f"nk_{prefix}_{secrets.token_urlsafe(32)}"
    key = await api_key_repository.insert(conn, name=data.name, prefix=prefix, key_hash=security.hash_token(raw),
                                          scopes=[s.value for s in data.scopes], created_by=actor.id)
    await audit.record(conn, actor, "api_key.created", target_type="api_key", target_id=key.id, detail={"scopes": key.scopes})
    return IssuedApiKey(**vars(key), key=raw)


async def revoke_api_key(conn: asyncpg.Connection, actor: Actor, key_id: int) -> None:
    if not await api_key_repository.revoke(conn, key_id):
        raise AppError(ErrorCode.API_KEY_NOT_FOUND)
    await audit.record(conn, actor, "api_key.revoked", target_type="api_key", target_id=key_id)


# ---------------------------------------------------------------- しきい値
async def list_thresholds(conn: asyncpg.Connection) -> list[Threshold]:
    return await threshold_repository.list_all(conn)


async def set_threshold(conn: asyncpg.Connection, actor: Actor, metric: str, data: ThresholdIn) -> Threshold:
    t = await threshold_repository.update(conn, metric, data.warning, data.critical)
    if t is None:
        raise AppError(ErrorCode.ROUTE_NOT_FOUND, "しきい値の項目が存在しません。")
    await audit.record(conn, actor, "threshold.updated", target_type="threshold", target_id=metric,
                       detail={"warning": str(data.warning), "critical": str(data.critical)})
    return t


# ---------------------------------------------------------------- 監査ログ
async def list_audit_logs(conn: asyncpg.Connection, *, action: str | None, cursor: str | None,
                          limit: int) -> tuple[list[AuditLog], str | None]:
    c = decode_cursor(cursor, {"created_at", "id"})
    before = (parse_dt(c["created_at"]), int(c["id"])) if c else None
    rows = await audit_log_repository.list_page(conn, action_prefix=action, before=before, limit=limit + 1)
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        next_cursor = encode_cursor({"created_at": last.created_at, "id": last.id})
    return rows[:limit], next_cursor
