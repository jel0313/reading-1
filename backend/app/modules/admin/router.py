"""管理 API: 利用者・API キー・しきい値・監査ログ。"""
import secrets
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Path, Query, Response
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.api.deps import Admin, Conn, Reader, ThresholdWriter
from app.api.http import created
from app.api.pagination import decode_cursor, paginate, parse_dt
from app.api.schemas import CursorPage, InputModel, errors
from app.api.sql import Where
from app.core import security
from app.core.errors import AppError, ErrorCode
from app.core.permissions import API_KEY_SCOPES, Perm
from app.infra.audit import audit

router = APIRouter(tags=["admin"])
Id = Annotated[int, Path(ge=1)]
Role = Literal["viewer", "operator", "engineer", "admin"]


# ---------------------------------------------------------------- 利用者
class UserIn(InputModel):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=50)
    role: Role
    password: str = Field(min_length=1, max_length=200)


class UserUpdate(InputModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=50)
    role: Role | None = None
    is_active: bool | None = None


class UserOut(BaseModel):
    id: int
    email: str
    display_name: str
    role: Role
    is_active: bool
    created_at: datetime


@router.get("/admin/users", response_model=list[UserOut])
async def list_users(_: Admin, conn: Conn):
    return [dict(r) for r in await conn.fetch("SELECT id, email, display_name, role, is_active, created_at FROM users ORDER BY id")]


@router.post("/admin/users", response_model=UserOut, status_code=201, responses=errors(409, 422))
async def create_user(data: UserIn, actor: Admin, conn: Conn, response: Response):
    security.validate_password_policy(data.password, data.email)
    try:
        row = await conn.fetchrow(
            """INSERT INTO users (email, password_hash, display_name, role) VALUES ($1, $2, $3, $4)
               RETURNING id, email, display_name, role, is_active, created_at""",
            data.email, security.hash_password(data.password), data.display_name, data.role)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.USER_EMAIL_ALREADY_EXISTS)
    await audit(conn, "user.created", actor_id=actor.id, target_type="user", target_id=row["id"], detail={"role": data.role})
    created(response, f"/api/v1/admin/users/{row['id']}")
    return dict(row)


@router.patch("/admin/users/{user_id}", response_model=UserOut, responses=errors(403, 404))
async def update_user(user_id: Id, data: UserUpdate, actor: Admin, conn: Conn):
    if user_id == actor.id and (data.role not in (None, "admin") or data.is_active is False):
        raise AppError(ErrorCode.PERMISSION_DENIED, "自分自身の権限変更・無効化はできません。")
    async with conn.transaction():
        row = await conn.fetchrow(
            """UPDATE users SET display_name = COALESCE($2, display_name), role = COALESCE($3, role),
                                is_active = COALESCE($4, is_active)
               WHERE id = $1 RETURNING id, email, display_name, role, is_active, created_at""",
            user_id, data.display_name, data.role, data.is_active)
        if row is None:
            raise AppError(ErrorCode.USER_NOT_FOUND)
        if data.is_active is False:  # 無効化したら即ログアウトさせる
            await conn.execute("UPDATE refresh_tokens SET revoked_at = now() WHERE user_id = $1 AND revoked_at IS NULL", user_id)
        await audit(conn, "user.updated", actor_id=actor.id, target_type="user", target_id=user_id,
                    detail=data.model_dump(exclude_none=True))
    return dict(row)


# ---------------------------------------------------------------- API キー
class ApiKeyIn(InputModel):
    name: str = Field(min_length=1, max_length=50, examples=["SNMP poller 東京#1"])
    scopes: list[Perm] = Field(min_length=1)

    @field_validator("scopes")
    @classmethod
    def allowed(cls, v: list[Perm]) -> list[Perm]:
        bad = [s.value for s in v if s not in API_KEY_SCOPES]
        if bad:
            raise ValueError(f"API キーに付与できない scope です: {bad}")
        return sorted(set(v), key=lambda p: p.value)


class ApiKeyOut(BaseModel):
    id: int
    name: str
    prefix: str
    scopes: list[str]
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class ApiKeyCreated(ApiKeyOut):
    key: str  # 平文のキーはこの 1 回だけ返す（DB にはハッシュだけが残る）


@router.get("/admin/api-keys", response_model=list[ApiKeyOut])
async def list_keys(_: Admin, conn: Conn):
    return [dict(r) for r in await conn.fetch(
        "SELECT id, name, prefix, scopes, last_used_at, revoked_at, created_at FROM api_keys ORDER BY id DESC")]


@router.post("/admin/api-keys", response_model=ApiKeyCreated, status_code=201, responses=errors(422))
async def create_key(data: ApiKeyIn, actor: Admin, conn: Conn, response: Response):
    prefix = secrets.token_hex(4)
    raw = f"nk_{prefix}_{secrets.token_urlsafe(32)}"
    row = await conn.fetchrow(
        """INSERT INTO api_keys (name, prefix, key_hash, scopes, created_by) VALUES ($1, $2, $3, $4, $5)
           RETURNING id, name, prefix, scopes, last_used_at, revoked_at, created_at""",
        data.name, prefix, security.hash_token(raw), [s.value for s in data.scopes], actor.id)
    await audit(conn, "api_key.created", actor_id=actor.id, target_type="api_key", target_id=row["id"],
                detail={"scopes": row["scopes"]})
    created(response, f"/api/v1/admin/api-keys/{row['id']}")
    return {**dict(row), "key": raw}


@router.delete("/admin/api-keys/{key_id}", status_code=204, responses=errors(404))
async def revoke_key(key_id: Id, actor: Admin, conn: Conn):
    if not await conn.fetchval("UPDATE api_keys SET revoked_at = now() WHERE id = $1 AND revoked_at IS NULL RETURNING id", key_id):
        raise AppError(ErrorCode.API_KEY_NOT_FOUND)
    await audit(conn, "api_key.revoked", actor_id=actor.id, target_type="api_key", target_id=key_id)


# ---------------------------------------------------------------- しきい値
class ThresholdOut(BaseModel):
    metric: str
    alarm_type: str
    warning: float   # 出力は数値で返す（Decimal のままだと JSON では文字列 "70" になる）
    critical: float
    updated_at: datetime


class ThresholdIn(InputModel):
    warning: Decimal = Field(ge=0)
    critical: Decimal = Field(ge=0)

    @model_validator(mode="after")
    def order(self) -> "ThresholdIn":
        if self.warning >= self.critical:
            raise ValueError("warning は critical より小さくしてください。")
        return self


@router.get("/thresholds", response_model=list[ThresholdOut])
async def list_thresholds(_: Reader, conn: Conn):
    return [dict(r) for r in await conn.fetch("SELECT * FROM threshold_rules ORDER BY metric")]


@router.put("/thresholds/{metric}", response_model=ThresholdOut, responses=errors(404, 422))
async def put_threshold(metric: str, data: ThresholdIn, actor: ThresholdWriter, conn: Conn):
    """PUT = 「この値で丸ごと置き換える」。同じリクエストを何回送っても結果は同じ（冪等）。"""
    row = await conn.fetchrow(
        "UPDATE threshold_rules SET warning = $2, critical = $3, updated_at = now() WHERE metric = $1 RETURNING *",
        metric, data.warning, data.critical)
    if row is None:
        raise AppError(ErrorCode.ROUTE_NOT_FOUND, "しきい値の項目が存在しません。")
    await audit(conn, "threshold.updated", actor_id=actor.id, target_type="threshold", target_id=metric,
                detail={"warning": str(data.warning), "critical": str(data.critical)})
    return dict(row)


# ---------------------------------------------------------------- 監査ログ
class AuditOut(BaseModel):
    id: int
    actor_id: int | None
    actor_type: str
    actor_name: str | None
    action: str
    target_type: str | None
    target_id: str | None
    ip_address: str | None
    request_id: str | None
    detail: dict[str, Any]
    created_at: datetime


@router.get("/admin/audit-logs", response_model=CursorPage[AuditOut])
async def audit_logs(_: Admin, conn: Conn, action: Annotated[str | None, Query(max_length=50)] = None,
                     cursor: Annotated[str | None, Query(max_length=300)] = None,
                     limit: Annotated[int, Query(ge=1, le=200)] = 50):
    w = Where()
    if action:
        w.add("g.action LIKE {} || '%'", action.replace("%", "").replace("_", "\\_"))
    c = decode_cursor(cursor, {"created_at", "id"})
    if c:
        w.add("(g.created_at, g.id) < ({}, {})", parse_dt(c["created_at"]), int(c["id"]))
    lim = w.param(limit + 1)
    rows = await conn.fetch(
        f"""SELECT g.*, CASE g.actor_type WHEN 'user' THEN u.display_name ELSE k.name END AS actor_name
            FROM audit_logs g LEFT JOIN users u ON g.actor_type = 'user' AND u.id = g.actor_id
            LEFT JOIN api_keys k ON g.actor_type = 'api_key' AND k.id = g.actor_id
            WHERE {w.sql} ORDER BY g.created_at DESC, g.id DESC LIMIT {lim}""", *w.params)
    items, nxt = paginate([dict(r) for r in rows], limit, ["created_at", "id"])
    return CursorPage(items=items, next_cursor=nxt)
