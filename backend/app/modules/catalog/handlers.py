"""
カタログのイベント購読者。

API サーバーが複数台でも、Redis キャッシュは共有なので 1 回消せば全台に効く。
API 側でも即時に消しているが、イベント経由でも消すことで「別経路の更新（API キーでの在庫更新など）」も確実に反映する。
"""
from typing import Any

import asyncpg

from app.infra import cache
from app.infra.outbox import subscribe


@subscribe("product.created", "product.updated", "product.deleted", "inventory.changed")
async def invalidate_product_cache(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    await cache.invalidate(cache.product_key(int(event["data"]["product_id"])))
