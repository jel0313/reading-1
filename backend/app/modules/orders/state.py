"""
注文のステートマシン（状態遷移）。

                       ┌──────────── cancelled ◄──────────┐
                       │                                   │
  pending_payment ──► paid ──► processing ──► shipped ──► delivered
        │               │           │
        └─► cancelled   └───────────┴──► refunded（支払い後のキャンセル＝返金）

「どの状態からどの状態へ行けるか」を 1 か所に表で定義する。
if 文を各所に散らばらせると、「発送済みなのにキャンセルできてしまう」等のバグが生まれる。
"""
from typing import Any

import asyncpg

from app.core.errors import AppError, ErrorCode
from app.infra.outbox import add_event

TRANSITIONS: dict[str, set[str]] = {
    "pending_payment": {"paid", "cancelled"},
    "paid": {"processing", "shipped", "refunded"},
    "processing": {"shipped", "refunded"},
    "shipped": {"delivered"},
    "delivered": set(),
    "cancelled": set(),
    "refunded": set(),
}

# 遷移したときに記録するタイムスタンプ列
TIMESTAMP_COLUMN = {"paid": "paid_at", "shipped": "shipped_at", "delivered": "delivered_at",
                    "cancelled": "cancelled_at", "refunded": "cancelled_at"}


def can_transition(current: str, to: str) -> bool:
    return to in TRANSITIONS.get(current, set())


async def transition(conn: asyncpg.Connection, order: dict[str, Any] | asyncpg.Record, to: str, *,
                     actor_id: int | None, note: str = "") -> None:
    """トランザクション内で呼ぶ。状態チェック → 更新 → 履歴 → イベント を一括で行う。"""
    current = order["status"]
    if not can_transition(current, to):
        raise AppError(ErrorCode.ORDER_INVALID_TRANSITION, details=[{"from": current, "to": to,
                                                                     "allowed": sorted(TRANSITIONS.get(current, set()))}])
    ts_col = TIMESTAMP_COLUMN.get(to)
    ts_sql = f", {ts_col} = now()" if ts_col else ""
    # WHERE status = 現在の状態: 同時に別の遷移が起きていたら 0 行更新になる（楽観的な排他）
    updated = await conn.fetchval(
        f"UPDATE orders SET status = $2, version = version + 1{ts_sql} WHERE id = $1 AND status = $3 RETURNING id",
        order["id"], to, current,
    )
    if updated is None:
        raise AppError(ErrorCode.ORDER_INVALID_TRANSITION, "注文の状態が他の操作で変更されました。再読み込みしてください。")
    await conn.execute(
        "INSERT INTO order_status_history (order_id, from_status, to_status, actor_id, note) VALUES ($1, $2, $3, $4, $5)",
        order["id"], current, to, actor_id, note,
    )
    await add_event(conn, f"order.{to}", "order", order["id"], {
        "order_id": order["id"], "order_number": order["order_number"], "shop_id": order["shop_id"],
        "user_id": order["user_id"], "total": order["total"], "from": current, "to": to,
    })
