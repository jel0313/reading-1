"""ショップに関係するイベントを、そのショップの Webhook 送信キューへ流す購読者。"""
from typing import Any

import asyncpg

from app.infra.outbox import subscribe
from app.modules.webhooks.service import create_deliveries


@subscribe("order.created", "order.paid", "order.shipped", "order.delivered", "order.cancelled", "order.refunded",
           "product.created", "product.updated", "product.deleted")
async def fanout_shop_event(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    await create_deliveries(conn, int(event["data"]["shop_id"]), event)


@subscribe("inventory.low_stock")
async def fanout_low_stock(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    shop_id = await conn.fetchval("SELECT shop_id FROM products WHERE id = $1", event["data"]["product_id"])
    if shop_id:
        await create_deliveries(conn, shop_id, event)
