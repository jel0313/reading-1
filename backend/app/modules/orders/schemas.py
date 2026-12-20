from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.api.schemas import InputModel

OrderStatus = Literal["pending_payment", "paid", "processing", "shipped", "delivered", "cancelled", "refunded"]


class CheckoutIn(InputModel):
    address_id: int = Field(ge=1)
    coupon_codes: list[str] = Field(default_factory=list, max_length=10)


class OrderItemOut(BaseModel):
    id: int
    variant_id: int
    product_id: int
    product_name: str
    variant_name: str
    sku: str
    unit_price: int
    quantity: int
    line_total: int


class HistoryOut(BaseModel):
    from_status: str | None
    to_status: str
    note: str
    created_at: datetime


class ShipmentOut(BaseModel):
    carrier: str
    tracking_number: str
    shipped_at: datetime
    delivered_at: datetime | None


class OrderOut(BaseModel):
    id: int
    order_number: str
    checkout_id: UUID
    user_id: int
    shop_id: int
    shop_name: str
    status: OrderStatus
    subtotal: int
    discount: int
    shipping_fee: int
    tax: int
    total: int
    shipping_address: dict[str, Any]
    created_at: datetime
    paid_at: datetime | None
    shipped_at: datetime | None
    delivered_at: datetime | None
    cancelled_at: datetime | None
    items: list[OrderItemOut] = []
    history: list[HistoryOut] = []
    shipment: ShipmentOut | None = None


class OrderSummary(BaseModel):
    id: int
    order_number: str
    shop_id: int
    shop_name: str
    status: OrderStatus
    total: int
    item_count: int
    created_at: datetime


class CheckoutOut(BaseModel):
    id: UUID
    status: Literal["pending_payment", "paid", "expired", "cancelled"]
    total_amount: int
    expires_at: datetime
    created_at: datetime
    orders: list[OrderOut]


class CheckoutPreviewShop(BaseModel):
    shop_id: int
    shop_name: str
    subtotal: int
    discount: int
    shipping_fee: int
    tax: int
    total: int
    coupon_code: str | None


class CheckoutPreview(BaseModel):
    shops: list[CheckoutPreviewShop]
    total: int


class CancelIn(InputModel):
    reason: str = Field(default="", max_length=500)


class ShipIn(InputModel):
    carrier: str = Field(min_length=1, max_length=50)
    tracking_number: str = Field(pattern=r"^[A-Za-z0-9\-]{4,40}$")
