from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import InputModel

Role = Literal["user", "admin"]


class UserOut(BaseModel):
    """
    レスポンス用。password_hash や failed_login_count など内部情報は含めない。
    → response_model に指定すると、DB の行に余計な列があってもここに無い項目は自動で落ちる。
    """

    id: int
    email: str
    display_name: str
    role: Role
    is_active: bool
    created_at: datetime


class UserUpdateSelf(InputModel):
    """本人が変更できる項目（role は含めない！）"""

    display_name: str | None = Field(default=None, min_length=1, max_length=50)


class UserUpdateByAdmin(InputModel):
    """管理者が変更できる項目"""

    display_name: str | None = Field(default=None, min_length=1, max_length=50)
    role: Role | None = None
    is_active: bool | None = None
