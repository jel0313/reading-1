"""全モジュール共通のスキーマ。"""
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class InputModel(BaseModel):
    """
    リクエストボディの基底クラス。
    extra="forbid": 未定義の項目が来たら 422（{"role": "admin"} を混ぜる権限昇格＝マスアサインメント攻撃対策）
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CursorPage(BaseModel, Generic[T]):
    """
    カーソル方式のページング。
    OFFSET 方式は「OFFSET 100000」で 10 万行を読み飛ばすため深いページほど遅く、
    途中で行が追加されると重複・抜けが起きる。カーソル方式は「最後に見た行の続き」から読むので常に速い。
    """

    items: list[T]
    next_cursor: str | None


class OffsetPage(BaseModel, Generic[T]):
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
    error: ErrorBody


def errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """ルーターの responses= に渡すと /docs にエラー形式が表示される。"""
    return {s: {"model": ErrorResponse} for s in statuses}


class Message(BaseModel):
    message: str
