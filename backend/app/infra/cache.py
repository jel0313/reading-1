"""
キャッシュ（Cache-Aside パターン）。

  読み取り: ① Redis を見る → あれば返す（ヒット）
            ② なければ DB から読み、Redis に TTL 付きで保存して返す（ミス）
  更新時  : DB を更新したらキャッシュを削除する（次の読み取りで作り直される）

【注意点】
- Redis が落ちてもサービスは止めない（キャッシュは「あれば速い」だけのもの）→ 例外は握りつぶしてログ
- TTL を必ず付ける（削除漏れがあってもいずれ正しい値に戻る）
"""
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.infra.metrics import CACHE_REQUESTS
from app.infra.redis import get_redis

logger = logging.getLogger(__name__)


async def get_or_set(key: str, ttl_seconds: int, loader: Callable[[], Awaitable[Any]]) -> Any:
    try:
        cached = await get_redis().get(key)
        if cached is not None:
            CACHE_REQUESTS.labels(result="hit").inc()
            return json.loads(cached)
    except Exception:
        logger.warning("cache get failed", extra={"extra_fields": {"key": key}})
    CACHE_REQUESTS.labels(result="miss").inc()
    value = await loader()
    if value is not None:
        try:
            await get_redis().set(key, json.dumps(value, default=str), ex=ttl_seconds)
        except Exception:
            logger.warning("cache set failed", extra={"extra_fields": {"key": key}})
    return value


async def invalidate(*keys: str) -> None:
    try:
        if keys:
            await get_redis().delete(*keys)
    except Exception:
        logger.warning("cache invalidate failed", extra={"extra_fields": {"keys": keys}})


def product_key(product_id: int) -> str:
    return f"cache:product:{product_id}"


CATEGORY_TREE_KEY = "cache:categories:tree"
FEATURE_FLAGS_KEY = "cache:feature_flags"
