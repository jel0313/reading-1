from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import InputModel

MemberRole = Literal["owner", "member"]


class ProjectCreate(InputModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)


class ProjectUpdate(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)


class ProjectOut(BaseModel):
    id: int
    name: str
    description: str
    owner_id: int
    my_role: MemberRole  # ログイン中ユーザーのこのプロジェクトでの役割
    task_count: int = 0
    created_at: datetime
    updated_at: datetime


class MemberAdd(InputModel):
    email: EmailStr


class MemberOut(BaseModel):
    user_id: int
    email: str
    display_name: str
    role: MemberRole
    joined_at: datetime


class ProjectStats(BaseModel):
    todo: int = 0
    doing: int = 0
    done: int = 0
    overdue: int = 0
