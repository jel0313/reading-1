from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from app.api.schemas import InputModel

ProductStatus = Literal["draft", "published", "archived"]
SortKey = Literal["new", "price_asc", "price_desc", "rating"]


class CategoryNode(BaseModel):
    id: int
    name: str
    slug: str
    children: list["CategoryNode"] = []


class VariantIn(InputModel):
    sku: str = Field(pattern=r"^[A-Za-z0-9\-_]{2,64}$")
    name: str = Field(min_length=1, max_length=100)
    price: int = Field(ge=0, le=10_000_000)
    compare_at_price: int | None = Field(default=None, ge=0)
    attributes: dict[str, str] = Field(default_factory=dict, max_length=10)
    initial_stock: int = Field(default=0, ge=0, le=1_000_000)

    @model_validator(mode="after")
    def check_compare(self) -> "VariantIn":
        if self.compare_at_price is not None and self.compare_at_price < self.price:
            raise ValueError("compare_at_price（定価）は price 以上にしてください。")
        return self


class VariantUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    price: int | None = Field(default=None, ge=0, le=10_000_000)
    compare_at_price: int | None = Field(default=None, ge=0)
    attributes: dict[str, str] | None = None
    is_active: bool | None = None


class ProductCreate(InputModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10_000)
    category_id: int | None = None
    status: ProductStatus = "draft"
    variants: list[VariantIn] = Field(min_length=1, max_length=50)


class ProductUpdate(InputModel):
    version: int = Field(ge=1, description="楽観的ロック用。取得時の version を送る")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10_000)
    category_id: int | None = None
    status: ProductStatus | None = None


class VariantOut(BaseModel):
    id: int
    sku: str
    name: str
    price: int
    compare_at_price: int | None
    attributes: dict[str, Any]
    is_active: bool
    available: int  # 販売可能数 = on_hand - reserved
    on_hand: int | None = None  # 出店者向けのみ
    reserved: int | None = None


class ImageOut(BaseModel):
    id: int
    url: str
    content_type: str
    sort_order: int


class ProductSummary(BaseModel):
    id: int
    shop_id: int
    shop_name: str
    name: str
    min_price: int
    rating_avg: Decimal
    rating_count: int
    in_stock: bool
    thumbnail_url: str | None = None
    created_at: datetime


class ProductDetail(BaseModel):
    id: int
    shop_id: int
    shop_name: str
    shop_slug: str
    category_id: int | None
    name: str
    description: str
    status: ProductStatus
    min_price: int
    rating_avg: Decimal
    rating_count: int
    version: int
    variants: list[VariantOut]
    images: list[ImageOut]
    created_at: datetime
    updated_at: datetime


class Facets(BaseModel):
    categories: list[dict[str, Any]]
    price_min: int | None
    price_max: int | None
    total: int


class SearchResult(BaseModel):
    items: list[ProductSummary]
    next_cursor: str | None
    facets: Facets | None = None  # 1 ページ目のみ（2 ページ目以降は再計算しない）
