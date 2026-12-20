"""機能フラグ。DB の値を Redis に 30 秒キャッシュして、毎リクエスト DB を読まないようにする。"""
import asyncpg

from app.infra import cache
from app.infra.db import get_pool


async def _load() -> dict[str, bool]:
    rows = await get_pool().fetch("SELECT key, enabled FROM feature_flags")
    return {r["key"]: r["enabled"] for r in rows}


async def all_flags() -> dict[str, bool]:
    return await cache.get_or_set(cache.FEATURE_FLAGS_KEY, 30, _load)


async def is_enabled(key: str) -> bool:
    return bool((await all_flags()).get(key, False))


async def set_flag(conn: asyncpg.Connection, key: str, enabled: bool) -> None:
    await conn.execute("UPDATE feature_flags SET enabled = $2, updated_at = now() WHERE key = $1", key, enabled)
    await cache.invalidate(cache.FEATURE_FLAGS_KEY)
