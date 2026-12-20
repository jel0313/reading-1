"""
冪等キー（Idempotency-Key）の処理。

【問題】
「注文確定」ボタンを押した直後に通信が切れた。クライアントは結果が分からないので再送する。
→ サーバー側で 2 回処理されると二重注文・二重課金になる。

【解決】
クライアントがリクエストごとにユニークなキー（UUID）を Idempotency-Key ヘッダーに付ける。
サーバーは (ユーザー, キー) で 1 回目の結果を保存し、2 回目以降は保存した結果をそのまま返す。

  1回目: INSERT(processing) → 処理 → 結果を保存(completed) → 返す
  2回目: INSERT が UNIQUE 違反 → 保存済みの結果を返す（処理はしない）
  処理中に2回目: 409 IDEMPOTENCY_KEY_IN_PROGRESS
  同じキーで中身が違う: 422 IDEMPOTENCY_KEY_MISMATCH（クライアントのバグ）

ビジネスエラー(4xx)の場合はキーを削除し、ユーザーが入力を直して同じキーで再試行できるようにしている
（Stripe はエラーも保存する方式。どちらにもメリットがある）。
"""
import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg

from app.core.errors import AppError, ErrorCode


def request_hash(body: Any) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


async def run_idempotent(
    conn: asyncpg.Connection,
    *,
    user_id: int,
    key: str | None,
    method: str,
    path: str,
    body: Any,
    handler: Callable[[], Awaitable[tuple[int, Any]]],
) -> tuple[int, Any, bool]:
    """(ステータス, ボディ, 再送かどうか) を返す。"""
    if not key:
        raise AppError(ErrorCode.IDEMPOTENCY_KEY_REQUIRED)
    if len(key) > 100:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Idempotency-Key が長すぎます。")
    rhash = request_hash(body)
    inserted = await conn.fetchval(
        """
        INSERT INTO idempotency_keys (user_id, key, method, path, request_hash)
        VALUES ($1, $2, $3, $4, $5)
        ON CONFLICT (user_id, key) DO NOTHING
        RETURNING id
        """,
        user_id, key, method, path, rhash,
    )
    if inserted is None:
        row = await conn.fetchrow(
            "SELECT request_hash, status, response_status, response_body, path FROM idempotency_keys WHERE user_id = $1 AND key = $2",
            user_id, key,
        )
        if row["request_hash"] != rhash or row["path"] != path:
            raise AppError(ErrorCode.IDEMPOTENCY_KEY_MISMATCH)
        if row["status"] == "processing":
            raise AppError(ErrorCode.IDEMPOTENCY_KEY_IN_PROGRESS, headers={"Retry-After": "1"})
        return row["response_status"], row["response_body"], True

    try:
        status, response = await handler()
    except BaseException:
        await conn.execute("DELETE FROM idempotency_keys WHERE id = $1", inserted)
        raise
    await conn.execute(
        "UPDATE idempotency_keys SET status = 'completed', response_status = $2, response_body = $3 WHERE id = $1",
        inserted, status, response,
    )
    return status, response, False
