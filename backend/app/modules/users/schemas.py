from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.api.schemas import InputModel


class UserOut(BaseModel):
    id: int
    email: str
    display_name: str
    role: Literal["customer", "support", "admin"]
    status: Literal["active", "suspended"]
    email_verified_at: datetime | None
    mfa_enabled: bool
    created_at: datetime


class UserUpdateSelf(InputModel):
    display_name: str = Field(min_length=1, max_length=50)


class AddressIn(InputModel):
    name: str = Field(min_length=1, max_length=50)
    postal_code: str = Field(pattern=r"^\d{3}-?\d{4}$")
    prefecture: str = Field(min_length=2, max_length=10)
    city: str = Field(min_length=1, max_length=50)
    line1: str = Field(min_length=1, max_length=100)
    line2: str = Field(default="", max_length=100)
    phone: str = Field(pattern=r"^0\d{1,4}-?\d{1,4}-?\d{3,4}$")
    is_default: bool = False


class AddressUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    postal_code: str | None = Field(default=None, pattern=r"^\d{3}-?\d{4}$")
    prefecture: str | None = Field(default=None, min_length=2, max_length=10)
    city: str | None = Field(default=None, min_length=1, max_length=50)
    line1: str | None = Field(default=None, min_length=1, max_length=100)
    line2: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, pattern=r"^0\d{1,4}-?\d{1,4}-?\d{3,4}$")
    is_default: bool | None = None


class AddressOut(BaseModel):
    id: int
    name: str
    postal_code: str
    prefecture: str
    city: str
    line1: str
    line2: str
    phone: str
    is_default: bool
    created_at: datetime
