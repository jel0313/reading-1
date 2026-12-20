"""
バックグラウンドジョブ（PostgreSQL をキューとして使う）。

【なぜジョブにするのか】
メール送信・Webhook 送信・画像処理などは「遅い」「失敗しうる」。API の中で直接やると
レスポンスが遅くなり、失敗時に API ごとエラーになる。→ ジョブとして登録し、ワーカーが後で処理する。

【流れ】
  API:    enqueue(conn, "send_email", {...})    ← 業務データと同じトランザクションで登録できる
  Worker: claim → 実行 → 成功: succeeded
                         → 失敗: 指数バックオフで再実行（2, 4, 8, 16...秒後）
                         → 上限回数失敗: dead（人が調査する。いわゆるデッドレターキュー）

【SKIP LOCKED】
  SELECT ... FOR UPDATE SKIP LOCKED は「他のワーカーがロック中の行は飛ばす」。
  ワーカーを何台並べても、同じジョブを二重に処理しない。
"""
import asyncio
import logging
import os
import random
import socket
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

from app.infra.metrics import JOBS_PROCESSED

logger = logging.getLogger(__name__)

JobHandler = Callable[[asyncpg.Connection, dict[str, Any]], Awaitable[None]]
_handlers: dict[str, JobHandler] = {}

WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"


def job_handler(job_type: str) -> Callable[[JobHandler], JobHandler]:
    """デコレータでジョブの種類と処理関数を登録する（レジストリパターン）。"""

    def deco(fn: JobHandler) -> JobHandler:
        _handlers[job_type] = fn
        return fn

    return deco


async def enqueue(
    conn: asyncpg.Connection,
    job_type: str,
    payload: dict[str, Any] | None = None,
    *,
    delay_seconds: int = 0,
    max_attempts: int = 5,
    dedupe_key: str | None = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO jobs (type, payload, run_at, max_attempts, dedupe_key)
        VALUES ($1, $2, now() + make_interval(secs => $3), $4, $5)
        ON CONFLICT (dedupe_key) DO NOTHING
        """,
        job_type, payload or {}, delay_seconds, max_attempts, dedupe_key,
    )


def backoff_seconds(attempts: int) -> float:
    # 指数バックオフ + ジッター（全ワーカーが同時に再試行して相手を叩きのめすのを防ぐ）
    return min(2 ** attempts, 3600) + random.uniform(0, 1)  # noqa: S311  暗号用途ではない


async def _claim(pool: asyncpg.Pool, limit: int) -> list[asyncpg.Record]:
    return await pool.fetch(
        """
        UPDATE jobs SET status = 'running', locked_at = now(), locked_by = $1, attempts = attempts + 1
        WHERE id IN (
            SELECT id FROM jobs
            WHERE status = 'queued' AND run_at <= now()
            ORDER BY run_at
            LIMIT $2
            FOR UPDATE SKIP LOCKED
        )
        RETURNING id, type, payload, attempts, max_attempts
        """,
        WORKER_ID, limit,
    )


async def _execute(pool: asyncpg.Pool, job: asyncpg.Record) -> None:
    handler = _handlers.get(job["type"])
    try:
        if handler is None:
            raise RuntimeError(f"no handler for job type {job['type']}")
        async with pool.acquire() as conn:
            await handler(conn, job["payload"])
        await pool.execute("UPDATE jobs SET status = 'succeeded', finished_at = now(), last_error = NULL WHERE id = $1", job["id"])
        JOBS_PROCESSED.labels(type=job["type"], result="succeeded").inc()
    except Exception as exc:  # ジョブの失敗はワーカーを落とさず記録して再試行
        dead = job["attempts"] >= job["max_attempts"]
        next_run = datetime.now(timezone.utc) + timedelta(seconds=backoff_seconds(job["attempts"]))
        await pool.execute(
            """
            UPDATE jobs SET status = $2, last_error = $3, run_at = $4, locked_at = NULL, locked_by = NULL,
                            finished_at = CASE WHEN $2 = 'dead' THEN now() END
            WHERE id = $1
            """,
            job["id"], "dead" if dead else "queued", f"{type(exc).__name__}: {exc}"[:2000], next_run,
        )
        JOBS_PROCESSED.labels(type=job["type"], result="dead" if dead else "retry").inc()
        logger.warning("job failed", extra={"extra_fields": {"job_id": job["id"], "type": job["type"],
                                                               "attempts": job["attempts"], "dead": dead, "error": str(exc)}})


async def run_once(pool: asyncpg.Pool, limit: int = 20) -> int:
    """実行可能なジョブを最大 limit 件処理して件数を返す（テストでも使う）。"""
    jobs = await _claim(pool, limit)
    # 1 件ずつ順番に処理（並列にしたいなら asyncio.gather + セマフォで同時実行数を制限する）
    for job in jobs:
        await _execute(pool, job)
    return len(jobs)


async def recover_stale(pool: asyncpg.Pool, stale_minutes: int = 5) -> None:
    """実行中のままワーカーが落ちたジョブを、キューに戻す。"""
    await pool.execute(
        "UPDATE jobs SET status = 'queued', locked_at = NULL, locked_by = NULL "
        "WHERE status = 'running' AND locked_at < now() - make_interval(mins => $1)",
        stale_minutes,
    )


async def drain(pool: asyncpg.Pool, max_rounds: int = 20) -> None:
    """テスト用: キューが空になるまで処理する（遅延ジョブは対象外）。"""
    for _ in range(max_rounds):
        if await run_once(pool) == 0:
            return
        await asyncio.sleep(0)
