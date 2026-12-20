from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import InputModel

TaskStatus = Literal["todo", "doing", "done"]
# 並び順は「許可リスト」で受け取る。生の文字列を ORDER BY に埋め込むと SQL インジェクションになる。
TaskSort = Literal["created_at", "-created_at", "due_date", "-due_date", "priority", "-priority"]


class TaskCreate(InputModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    status: TaskStatus = "todo"
    priority: int = Field(default=2, ge=1, le=3, description="1=高, 2=中, 3=低")
    assignee_id: int | None = None
    due_date: date | None = None


class TaskUpdate(InputModel):
    """
    PATCH 用。送られた項目だけ更新する（model_fields_set で判定）。
    version は必須: 楽観的ロック。読み込んだ時の version を送り返してもらい、
    その間に誰かが更新していたら 409 TASK_VERSION_CONFLICT にする。
    """

    version: int = Field(ge=1)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: TaskStatus | None = None
    priority: int | None = Field(default=None, ge=1, le=3)
    assignee_id: int | None = None  # null を送ると「担当者なし」に更新
    due_date: date | None = None


class TaskOut(BaseModel):
    id: int
    project_id: int
    title: str
    description: str
    status: TaskStatus
    priority: int
    assignee_id: int | None
    assignee_name: str | None = None
    due_date: date | None
    version: int
    created_by: int
    created_at: datetime
    updated_at: datetime


class CommentCreate(InputModel):
    body: str = Field(min_length=1, max_length=2000)


class CommentOut(BaseModel):
    id: int
    task_id: int
    author_id: int
    author_name: str
    body: str
    created_at: datetime
