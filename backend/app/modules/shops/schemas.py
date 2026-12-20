from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.api.schemas import InputModel
from app.core.permissions import API_KEY_ALLOWED_SCOPES, Perm

ShopRole = Literal["owner", "manager", "staff"]


class ShopCreate(InputModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{2,39}$", description="ショップの URL に使う英数字")
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)


class ShopUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)


class ShopOut(BaseModel):
    id: int
    slug: str
    name: str
    description: str
    status: Literal["pending", "active", "suspended"]
    owner_id: int
    created_at: datetime
    my_role: ShopRole | None = None
    my_permissions: list[str] | None = None


class MemberAdd(InputModel):
    email: EmailStr
    role: Literal["manager", "staff"]  # owner は追加できない


class MemberUpdate(InputModel):
    role: Literal["manager", "staff"]


class MemberOut(BaseModel):
    user_id: int
    email: str
    display_name: str
    role: ShopRole
    created_at: datetime


class ApiKeyCreate(InputModel):
    name: str = Field(min_length=1, max_length=50)
    scopes: list[Perm] = Field(min_length=1)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)

    @field_validator("scopes")
    @classmethod
    def only_allowed(cls, v: list[Perm]) -> list[Perm]:
        bad = [s.value for s in v if s not in API_KEY_ALLOWED_SCOPES]
        if bad:
            raise ValueError(f"API キーに付与できない scope です: {bad}")
        return sorted(set(v), key=lambda p: p.value)


class ApiKeyOut(BaseModel):
    id: int
    name: str
    prefix: str
    scopes: list[str]
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class ApiKeyCreated(ApiKeyOut):
    key: str  # 平文のキーはこのレスポンスで 1 回だけ返す（DB にはハッシュしか残らない）
