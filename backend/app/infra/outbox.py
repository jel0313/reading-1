"""
Transactional Outbox ＋ イベント購読（イベント駆動アーキテクチャ）。

【全体の流れ】
  ① サービス層:   注文を保存する同じトランザクションで add_event(conn, "order.paid", ...)
  ② ワーカー:     relay_once() が未配信イベントを読み、購読者ごとにジョブを作る（ファンアウト）
  ③ ワーカー:     各ジョブが購読者（通知・Webhook・メール・キャッシュ削除…）を実行
                  1 つの購読者が失敗しても、他の購読者には影響しない＆個別にリトライされる

【なぜ直接呼ばないのか】
  注文処理の中で通知やメールを直接呼ぶと、注文モジュールが通知モジュールに依存してしまう（密結合）。
  イベントを発行するだけにすれば、注文モジュールは「誰が聞いているか」を知らなくてよい（疎結合）。
  購読者を増やしても注文のコードは変わらない。
"""
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg

from app.infra import jobs
from app.infra.metrics import OUTBOX_PUBLISHED

logger = logging.getLogger(__name__)

EventHandler = Callable[[asyncpg.Connection, dict[str, Any]], Awaitable[None]]
# event_type -> [(購読者名, 関数)]
_subscribers: dict[str, list[tuple[str, EventHandler]]] = {}
_by_name: dict[str, EventHandler] = {}


def subscribe(*event_types: str) -> Callable[[EventHandler], EventHandler]:
    def deco(fn: EventHandler) -> EventHandler:
        name = f"{fn.__module__}.{fn.__name__}"
        _by_name[name] = fn
        for et in event_types:
            _subscribers.setdefault(et, []).append((name, fn))
        return fn

    return deco


async def add_event(
    conn: asyncpg.Connection, event_type: str, aggregate_type: str, aggregate_id: Any, payload: dict[str, Any]
) -> uuid.UUID:
    event_id = uuid.uuid4()
    await conn.execute(
        "INSERT INTO outbox_events (id, aggregate_type, aggregate_id, event_type, payload) VALUES ($1, $2, $3, $4, $5)",
        event_id, aggregate_type, str(aggregate_id), event_type, payload,
    )
    return event_id


async def relay_once(pool: asyncpg.Pool, batch: int = 100) -> int:
    async with pool.acquire() as conn:
        async with conn.transaction():
            rows = await conn.fetch(
                """
                SELECT id, event_type, aggregate_type, aggregate_id, payload, created_at
                FROM outbox_events WHERE published_at IS NULL
                ORDER BY created_at LIMIT $1
                FOR UPDATE SKIP LOCKED
                """,
                batch,
            )
            for row in rows:
                event = {
                    "id": str(row["id"]), "type": row["event_type"], "aggregate_type": row["aggregate_type"],
                    "aggregate_id": row["aggregate_id"], "data": row["payload"], "created_at": row["created_at"].isoformat(),
                }
                for name, _ in _subscribers.get(row["event_type"], []):
                    # dedupe_key で「同じイベント×同じ購読者」のジョブが二重に作られないようにする
                    await jobs.enqueue(conn, "event.dispatch", {"handler": name, "event": event},
                                       dedupe_key=f"evt:{row['id']}:{name}")
                await conn.execute("UPDATE outbox_events SET published_at = now() WHERE id = $1", row["id"])
                OUTBOX_PUBLISHED.labels(event_type=row["event_type"]).inc()
    return len(rows)


@jobs.job_handler("event.dispatch")
async def _dispatch(conn: asyncpg.Connection, payload: dict[str, Any]) -> None:
    handler = _by_name.get(payload["handler"])
    if handler is None:
        raise RuntimeError(f"unknown event handler {payload['handler']}")
    await handler(conn, payload["event"])
