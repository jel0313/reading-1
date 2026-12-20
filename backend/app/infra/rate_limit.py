"""
Redis を使ったレート制限（スライディングウィンドウ・ソート済みセット方式）。

  ZADD   key now now        ... アクセス時刻を記録（スコア=時刻）
  ZREMRANGEBYSCORE key 0 now-window ... ウィンドウ外の古い記録を削除
  ZCARD  key                ... ウィンドウ内の件数
これを MULTI/EXEC（パイプライン・トランザクション）でまとめて実行する。

サーバーが何台あっても Redis で共有カウントするので、正しく制限できる
（v1 のメモリ版は台数分だけ制限が緩くなる問題があった）。
"""
import time
import uuid

from app.core.errors import AppError, ErrorCode
from app.infra.redis import get_redis


async def hit(key: str, limit: int, window_seconds: int) -> None:
    r = get_redis()
    now = time.time()
    rkey = f"rl:{key}"
    async with r.pipeline(transaction=True) as pipe:
        pipe.zremrangebyscore(rkey, 0, now - window_seconds)
        pipe.zadd(rkey, {f"{now}:{uuid.uuid4().hex[:6]}": now})
        pipe.zcard(rkey)
        pipe.expire(rkey, window_seconds)
        _, _, count, _ = await pipe.execute()
    if count > limit:
        oldest = await r.zrange(rkey, 0, 0, withscores=True)
        retry_after = int(window_seconds - (now - oldest[0][1])) + 1 if oldest else window_seconds
        raise AppError(ErrorCode.RATE_LIMITED, headers={"Retry-After": str(max(retry_after, 1))})
