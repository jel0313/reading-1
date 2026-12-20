"""
共通スキーマ。

【使っているライブラリ】
- pydantic: リクエスト/レスポンスの型定義とバリデーション。FastAPI はこれを使って
  ① 受け取った JSON の検証 ② レスポンスの整形 ③ OpenAPI（/docs）の自動生成 を行う。
"""
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class InputModel(BaseModel):
    """
    リクエストボディ用の基底クラス。
    - extra="forbid": 定義していない項目が送られてきたら 422 にする。
      例) ユーザー更新 API に {"role": "admin"} を混ぜて権限昇格する「マスアサインメント攻撃」を防ぐ。
    - str_strip_whitespace: 前後の空白を自動で削る。
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Page(BaseModel, Generic[T]):
    """一覧 API の共通レスポンス（ページネーション）。"""

    items: list[T]
    total: int
    limit: int
    offset: int


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[dict[str, Any]] | None = None
    request_id: str


class ErrorResponse(BaseModel):
    """/docs にエラー形式を表示するためのモデル。"""

    error: ErrorBody


# ルーターの responses= に渡すと /docs に「このAPIはこのエラーを返す」と表示される
def error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {s: {"model": ErrorResponse} for s in statuses}
