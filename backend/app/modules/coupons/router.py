"""クーポン管理 API（出店者向け）。"""
from datetime import datetime
from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, Field, model_validator

from app.api.deps import Conn, ShopContext, shop_perm
from app.api.schemas import InputModel, errors
from app.api.sql import build_update_set
from app.core.errors import AppError, ErrorCode
from app.core.permissions import Perm

router = APIRouter(prefix="/shops/{shop_id}/coupons", tags=["coupons"])
CouponManage = Annotated[ShopContext, Depends(shop_perm(Perm.COUPON_MANAGE))]
COLS = "id, shop_id, code, kind, value, min_subtotal, max_discount, starts_at, ends_at, usage_limit, per_user_limit, used_count, is_active, created_at"


class CouponIn(InputModel):
    code: str = Field(pattern=r"^[A-Za-z0-9]{4,20}$")
    kind: Literal["percent", "fixed"]
    value: int = Field(gt=0)
    min_subtotal: int = Field(default=0, ge=0)
    max_discount: int | None = Field(default=None, gt=0)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    usage_limit: int | None = Field(default=None, gt=0)
    per_user_limit: int = Field(default=1, ge=1, le=100)

    @model_validator(mode="after")
    def check(self) -> "CouponIn":
        if self.kind == "percent" and self.value > 100:
            raise ValueError("percent の value は 100 以下にしてください。")
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("ends_at は starts_at より後にしてください。")
        return self


class CouponUpdate(InputModel):
    is_active: bool | None = None
    ends_at: datetime | None = None
    usage_limit: int | None = Field(default=None, gt=0)


class CouponOut(BaseModel):
    id: int
    shop_id: int
    code: str
    kind: str
    value: int
    min_subtotal: int
    max_discount: int | None
    starts_at: datetime
    ends_at: datetime | None
    usage_limit: int | None
    per_user_limit: int
    used_count: int
    is_active: bool
    created_at: datetime


@router.get("", response_model=list[CouponOut])
async def list_coupons(ctx: CouponManage, conn: Conn):
    return [dict(r) for r in await conn.fetch(f"SELECT {COLS} FROM coupons WHERE shop_id = $1 ORDER BY id DESC", ctx.shop_id)]


@router.post("", response_model=CouponOut, status_code=201, responses=errors(409, 422))
async def create_coupon(data: CouponIn, ctx: CouponManage, conn: Conn):
    try:
        row = await conn.fetchrow(
            f"""INSERT INTO coupons (shop_id, code, kind, value, min_subtotal, max_discount, starts_at, ends_at, usage_limit, per_user_limit)
                VALUES ($1, $2, $3, $4, $5, $6, COALESCE($7, now()), $8, $9, $10) RETURNING {COLS}""",
            ctx.shop_id, data.code.upper(), data.kind, data.value, data.min_subtotal, data.max_discount,
            data.starts_at, data.ends_at, data.usage_limit, data.per_user_limit,
        )
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.COUPON_CODE_ALREADY_EXISTS)
    return dict(row)


@router.patch("/{coupon_id}", response_model=CouponOut, responses=errors(404))
async def update_coupon(coupon_id: Annotated[int, Path(ge=1)], data: CouponUpdate, ctx: CouponManage, conn: Conn):
    fields = data.model_dump(exclude_unset=True)
    set_sql, values = build_update_set(fields, {"is_active", "ends_at", "usage_limit"}, start=3)
    if not set_sql:
        row = await conn.fetchrow(f"SELECT {COLS} FROM coupons WHERE id = $1 AND shop_id = $2", coupon_id, ctx.shop_id)
    else:
        row = await conn.fetchrow(f"UPDATE coupons SET {set_sql} WHERE id = $1 AND shop_id = $2 RETURNING {COLS}",
                                  coupon_id, ctx.shop_id, *values)
    if row is None:
        raise AppError(ErrorCode.COUPON_NOT_FOUND)
    return dict(row)
