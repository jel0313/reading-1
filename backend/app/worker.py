"""
バックグラウンドワーカー。 起動: python -m app.worker

API サーバーとは別プロセスで動き、以下をループ実行する。

  ┌──────────────────────── ループ ────────────────────────┐
  │ ① outbox リレー : 未配信イベント → 購読者ごとのジョブ  │
  │ ② ジョブ実行    : メール・Webhook・期限切れ処理 など   │
  │ ③ 定期タスク(60秒ごと):                                │
  │    - 期限切れチェックアウトの掃除                       │
  │    - 固まったジョブの回収                               │
  │    - 古いデータの削除（冪等キー・失効トークン）         │
  └─────────────────────────────────────────────────────────┘

【グレースフルシャットダウン】
SIGTERM（コンテナ停止時に送られる）を受けたら、新しいジョブを取らず、実行中のものを終えてから終了する。
途中で強制終了すると、ジョブが「実行中」のまま残る（→ recover_stale が後で回収する二重の保険あり）。
"""
import asyncio
import logging
import signal
import time

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.infra import jobs, outbox
from app.infra.db import close_pool, create_pool
from app.infra.redis import close_redis, create_redis
from app.modules import registry  # noqa: F401
from app.modules.orders.service import sweep_expired_checkouts

logger = logging.getLogger("app.worker")


async def periodic(pool) -> None:
    expired = await sweep_expired_checkouts(pool)
    await jobs.recover_stale(pool)
    await pool.execute("DELETE FROM idempotency_keys WHERE created_at < now() - interval '24 hours'")
    await pool.execute("DELETE FROM refresh_tokens WHERE expires_at < now() - interval '30 days'")
    await pool.execute("DELETE FROM jobs WHERE status = 'succeeded' AND finished_at < now() - interval '7 days'")
    if expired:
        logger.info("expired checkouts", extra={"extra_fields": {"count": expired}})


async def main() -> None:
    setup_logging(get_settings().log_level)
    pool = await create_pool()
    create_redis()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    logger.info("worker started", extra={"extra_fields": {"worker_id": jobs.WORKER_ID}})
    last_periodic = 0.0
    while not stop.is_set():
        try:
            relayed = await outbox.relay_once(pool)
            processed = await jobs.run_once(pool)
            if time.monotonic() - last_periodic > 60:
                await periodic(pool)
                last_periodic = time.monotonic()
            if relayed == 0 and processed == 0:
                # 何もなければ少し待つ（空ループで DB を叩き続けない）。stop が来たら即座に抜ける
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.5)
                except TimeoutError:
                    pass
        except Exception:
            logger.exception("worker loop error")  # DB 瞬断などでもワーカー自体は落とさない
            await asyncio.sleep(2)
    logger.info("worker stopping")
    await close_pool()
    await close_redis()


if __name__ == "__main__":
    asyncio.run(main())
