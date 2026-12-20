"""
イベント → 通知・メール の購読者。

注文モジュールは「order.paid が起きた」と発行するだけで、ここで何をするかは知らない（疎結合）。
新しい通知を増やしたいときは、このファイルに関数を足すだけでよい。
"""
from typing import Any

import asyncpg

from app.core.config import get_settings
from app.infra import jobs
from app.infra.outbox import subscribe
from app.modules.notifications.service import notify, shop_staff_ids


def _yen(n: int) -> str:
    return f"¥{n:,}"


@subscribe("order.created")
async def notify_shop_new_order(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    d = event["data"]
    for uid in await shop_staff_ids(conn, d["shop_id"]):
        await notify(conn, uid, "order.created", "新しい注文が入りました",
                     f"注文 {d['order_number']}（{_yen(d['total'])}）", {"order_id": d["order_id"], "shop_id": d["shop_id"]})


@subscribe("order.paid")
async def notify_customer_paid(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    d = event["data"]
    await notify(conn, d["user_id"], "order.paid", "お支払いが完了しました", f"注文 {d['order_number']}", {"order_id": d["order_id"]})
    email = await conn.fetchval("SELECT email FROM users WHERE id = $1", d["user_id"])
    await jobs.enqueue(conn, "email.send", {
        "to": email, "subject": f"【ご注文確認】{d['order_number']}",
        "body": f"ご注文ありがとうございます。\n注文番号: {d['order_number']}\n合計: {_yen(d['total'])}\n"
                f"{get_settings().public_base_url}/orders/{d['order_id']}",
    })
    for uid in await shop_staff_ids(conn, d["shop_id"], ("owner", "manager", "staff")):
        await notify(conn, uid, "order.paid", "注文の支払いが完了しました。発送の準備をしてください",
                     d["order_number"], {"order_id": d["order_id"], "shop_id": d["shop_id"]})


@subscribe("order.shipped")
async def notify_customer_shipped(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    d = event["data"]
    await notify(conn, d["user_id"], "order.shipped", "商品が発送されました", f"注文 {d['order_number']}", {"order_id": d["order_id"]})


@subscribe("order.delivered")
async def notify_customer_delivered(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    d = event["data"]
    await notify(conn, d["user_id"], "order.delivered", "商品が届きました。レビューを書きませんか？",
                 f"注文 {d['order_number']}", {"order_id": d["order_id"]})


@subscribe("order.cancelled", "order.refunded")
async def notify_cancelled(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    d = event["data"]
    label = "返金" if d["to"] == "refunded" else "キャンセル"
    await notify(conn, d["user_id"], event["type"], f"注文が{label}されました", f"注文 {d['order_number']}", {"order_id": d["order_id"]})
    for uid in await shop_staff_ids(conn, d["shop_id"]):
        await notify(conn, uid, event["type"], f"注文が{label}されました", d["order_number"],
                     {"order_id": d["order_id"], "shop_id": d["shop_id"]})


@subscribe("inventory.low_stock")
async def notify_low_stock(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    d = event["data"]
    row = await conn.fetchrow(
        "SELECT p.shop_id, p.name, v.sku FROM product_variants v JOIN products p ON p.id = v.product_id WHERE v.id = $1", d["variant_id"]
    )
    if row:
        for uid in await shop_staff_ids(conn, row["shop_id"], ("owner", "manager", "staff")):
            await notify(conn, uid, "inventory.low_stock", "在庫が少なくなっています",
                         f"{row['name']}（{row['sku']}）残り {d['available']} 点", {"variant_id": d["variant_id"], "shop_id": row["shop_id"]})


@subscribe("payment.auto_refunded")
async def notify_auto_refund(conn: asyncpg.Connection, event: dict[str, Any]) -> None:
    uid = await conn.fetchval("SELECT user_id FROM checkouts WHERE id = $1", event["data"]["checkout_id"])
    await notify(conn, uid, "payment.auto_refunded", "支払い期限後に決済されたため、自動で返金しました",
                 _yen(event["data"]["amount"]), event["data"])
