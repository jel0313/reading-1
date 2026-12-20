"""管理 API（利用者・API キー・しきい値・監査ログ）の入出力。"""
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from app.core.permissions import API_KEY_SCOPES, Perm
from app.schemas.common import InputModel

Role = Literal["viewer", "operator", "engineer", "admin"]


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

