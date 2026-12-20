"""
カーソル（キーセット）ページングの共通処理。

  1ページ目: ORDER BY created_at DESC, id DESC LIMIT 21
  次ページ : WHERE (created_at, id) < ($last_created_at, $last_id) ORDER BY ... LIMIT 21
             ↑ 行値比較（タプル比較）。インデックス (created_at DESC, id DESC) がそのまま使える。

LIMIT を「欲しい件数 + 1」にして、1 件多く取れたら「次がある」と判断する。
カーソルは base64 にした JSON。中身はクライアントが解釈しない「不透明な文字列」として扱ってもらう。
"""
import base64
import json
from datetime import datetime
from typing import Any

from app.core.errors import AppError, ErrorCode


def encode_cursor(values: dict[str, Any]) -> str:
    raw = json.dumps(values, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None, keys: set[str]) -> dict[str, Any] | None:
    if not cursor:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded))
        if not isinstance(data, dict) or set(data) != keys:
            raise ValueError
        return data
    except (ValueError, json.JSONDecodeError):
        raise AppError(ErrorCode.INVALID_CURSOR)


def parse_dt(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise AppError(ErrorCode.INVALID_CURSOR)
