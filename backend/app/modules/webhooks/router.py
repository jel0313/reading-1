"""Webhook エンドポイント管理 API（出店者向け）。"""
import secrets
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field, HttpUrl, field_validator

from app.api.deps import Conn, ShopContext, shop_perm
from app.api.schemas import InputModel, errors
from app.core import security
from app.core.errors import AppError, ErrorCode
from app.core.permissions import Perm
from app.infra.audit import audit
from app.modules.webhooks.service import (
    SUPPORTED_EVENTS,
    assert_safe_url,
    create_deliveries,
)

router = APIRouter(prefix="/shops/{shop_id}/webhooks", tags=["webhooks"])
Manage = Annotated[ShopContext, Depends(shop_perm(Perm.WEBHOOK_MANAGE))]
Id = Annotated[int, Path(ge=1)]
COLS = "id, url, events, is_active, failure_count, created_at"


def _check_events(v: list[str]) -> list[str]:
    bad = sorted(set(v) - SUPPORTED_EVENTS)
    if bad:
        raise ValueError(f"未対応のイベントです: {bad}")
    return sorted(set(v))


class EndpointIn(InputModel):
    url: HttpUrl
    events: list[str] = Field(min_length=1)

    @field_validator("events")
    @classmethod
    def check_events(cls, v: list[str]) -> list[str]:
        return _check_events(v)


class EndpointUpdate(InputModel):
    events: list[str] | None = Field(default=None, min_length=1)
    is_active: bool | None = None

    @field_validator("events")
    @classmethod
    def check_events(cls, v: list[str] | None) -> list[str] | None:
        return _check_events(v) if v is not None else v


class EndpointOut(BaseModel):
    id: int
    url: str
    events: list[str]
    is_active: bool
    failure_count: int
    created_at: datetime


class EndpointCreated(EndpointOut):
    secret: str  # 署名検証用の秘密鍵。表示はこの 1 回だけ


class DeliveryOut(BaseModel):
    id: int
    event_id: uuid.UUID
    event_type: str
    status: str
    attempts: int
    last_status_code: int | None
    last_error: str | None
    created_at: datetime
    delivered_at: datetime | None


@router.get("", response_model=list[EndpointOut])
async def list_endpoints(ctx: Manage, conn: Conn):
    return [dict(r) for r in await conn.fetch(f"SELECT {COLS} FROM webhook_endpoints WHERE shop_id = $1 ORDER BY id", ctx.shop_id)]


@router.post("", response_model=EndpointCreated, status_code=201, responses=errors(422))
async def create_endpoint(data: EndpointIn, ctx: Manage, conn: Conn):
    url = str(data.url)
    await assert_safe_url(url)
    secret = f"whsec_{secrets.token_urlsafe(32)}"
    row = await conn.fetchrow(
        f"INSERT INTO webhook_endpoints (shop_id, url, secret_enc, events) VALUES ($1, $2, $3, $4) RETURNING {COLS}",
        ctx.shop_id, url, security.encrypt(secret), data.events,
    )
    await audit(conn, "webhook.created", actor_id=ctx.actor.id_for_audit, shop_id=ctx.shop_id, target_type="webhook",
                target_id=row["id"], detail={"url": url})
    return {**dict(row), "secret": secret}


@router.patch("/{endpoint_id}", response_model=EndpointOut, responses=errors(404))
async def update_endpoint(endpoint_id: Id, data: EndpointUpdate, ctx: Manage, conn: Conn):
    row = await conn.fetchrow(
        f"""UPDATE webhook_endpoints SET events = COALESCE($3, events), is_active = COALESCE($4, is_active),
                   failure_count = CASE WHEN $4 THEN 0 ELSE failure_count END
            WHERE id = $1 AND shop_id = $2 RETURNING {COLS}""",
        endpoint_id, ctx.shop_id, data.events, data.is_active,
    )
    if row is None:
        raise AppError(ErrorCode.WEBHOOK_NOT_FOUND)
    return dict(row)


@router.delete("/{endpoint_id}", status_code=204, responses=errors(404))
async def delete_endpoint(endpoint_id: Id, ctx: Manage, conn: Conn):
    if not (await conn.execute("DELETE FROM webhook_endpoints WHERE id = $1 AND shop_id = $2", endpoint_id, ctx.shop_id)).endswith(" 1"):
        raise AppError(ErrorCode.WEBHOOK_NOT_FOUND)


@router.post("/{endpoint_id}/test", status_code=202, responses=errors(404))
async def send_test(endpoint_id: Id, ctx: Manage, conn: Conn) -> dict[str, Any]:
    """疎通確認用の ping イベントを送る。"""
    if not await conn.fetchval("SELECT 1 FROM webhook_endpoints WHERE id = $1 AND shop_id = $2", endpoint_id, ctx.shop_id):
        raise AppError(ErrorCode.WEBHOOK_NOT_FOUND)
    await conn.execute("UPDATE webhook_endpoints SET events = array_append(events, 'ping') WHERE id = $1 AND NOT ('ping' = ANY(events))", endpoint_id)
    event = {"id": str(uuid.uuid4()), "type": "ping", "data": {"shop_id": ctx.shop_id},
             "created_at": datetime.now(timezone.utc).isoformat()}
    async with conn.transaction():
        await create_deliveries(conn, ctx.shop_id, event)
    return {"event_id": event["id"]}


@router.get("/{endpoint_id}/deliveries", response_model=list[DeliveryOut], responses=errors(404))
async def deliveries(endpoint_id: Id, ctx: Manage, conn: Conn, limit: Annotated[int, Query(ge=1, le=100)] = 30):
    if not await conn.fetchval("SELECT 1 FROM webhook_endpoints WHERE id = $1 AND shop_id = $2", endpoint_id, ctx.shop_id):
        raise AppError(ErrorCode.WEBHOOK_NOT_FOUND)
    rows = await conn.fetch(
        """SELECT id, event_id, event_type, status, attempts, last_status_code, last_error, created_at, delivered_at
           FROM webhook_deliveries WHERE endpoint_id = $1 ORDER BY id DESC LIMIT $2""", endpoint_id, limit)
    return [dict(r) for r in rows]
