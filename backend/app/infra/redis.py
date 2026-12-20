"""
Redis クライアント。

【Redis の用途（このアプリ）】
| 用途 | キーの例 | 理由 |
|---|---|---|
| キャッシュ | cache:product:42 | DB への読み取りを減らす |
| レート制限 | rl:login:1.2.3.4 | 複数台のサーバーで共有したカウンタが必要 |
| 一時データ | oauth:state:xxx, ws:ticket:xxx | 数分で消えるデータを TTL 付きで置く |
| Pub/Sub | user:42 | WebSocket 通知を全サーバーに配る |
| 2FA セットアップ途中の秘密鍵 | mfa:setup:42 | 確定前の値を DB に入れない |
"""
from redis.asyncio import Redis

from app.core.config import get_settings

_redis: Redis | None = None


def create_redis() -> Redis:
    global _redis
    _redis = Redis.from_url(get_settings().redis_url, decode_responses=True)
    return _redis


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None


def get_redis() -> Redis:
    if _redis is None:
        raise RuntimeError("Redis is not initialized")
    return _redis
