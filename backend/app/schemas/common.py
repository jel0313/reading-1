"""
スキーマ層の共通部品。

スキーマ = API の入出力の形（Pydantic）。
  - 入力（〜In / 〜Update）: リクエストの検証。型・形式・範囲が違えば 422 で返す
  - 出力（〜Out）        : レスポンスの形。ここにない項目（パスワードのハッシュ等）は返らない
DB から取り出したデータの形は別に「モデル層」（app/models）にある。
"""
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
