"""認証 API の入出力。"""
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import InputModel


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class MeOut(BaseModel):
    id: int
    email: str
    display_name: str
    role: str
    permissions: list[str]
    created_at: datetime


class PasswordIn(InputModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)
