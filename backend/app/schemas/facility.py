"""エリア・局舎 API の入出力。"""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import InputModel

SiteType = Literal["core_dc", "central_office", "base_station"]


class AreaIn(InputModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{1,19}$", examples=["KANTO"])
    name: str = Field(min_length=1, max_length=50, examples=["関東"])


class AreaUpdate(InputModel):
    name: str = Field(min_length=1, max_length=50)


class AreaOut(BaseModel):
    id: int
    code: str
    name: str
    site_count: int = 0
    node_count: int = 0
    created_at: datetime


class SiteIn(InputModel):
    area_id: int = Field(ge=1)
    code: str = Field(pattern=r"^[A-Z]{3}-[A-Z0-9]{2,12}$", examples=["TKY-BS0001"])
    name: str = Field(min_length=1, max_length=100)
    site_type: SiteType
    prefecture: str = Field(min_length=2, max_length=10)
    address: str = Field(default="", max_length=200)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)


class SiteUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    address: str | None = Field(default=None, max_length=200)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)


class SiteOut(BaseModel):
    id: int
    area_id: int
    area_code: str
    code: str
    name: str
    site_type: SiteType
    prefecture: str
    address: str
    latitude: Decimal | None
    longitude: Decimal | None
    node_count: int = 0
    created_at: datetime
