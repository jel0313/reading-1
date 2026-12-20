"""
注文サービス。このプロジェクトで最も複雑なトランザクション。

【チェックアウト（注文確定）の流れ】※すべて 1 トランザクション
  ① カートを読み、購入可能か確認
  ② ショップごとにグループ化し、クーポンを検証（クーポン行は FOR UPDATE でロック）
  ③ 在庫を確保（variant_id 順にロック → デッドロック防止）
  ④ checkout（支払い単位）と orders（ショップごと）を作成。価格は注文時点のスナップショット
  ⑤ クーポン利用を記録（used_count を条件付きで +1）
  ⑥ カートを空にする
  ⑦ outbox に order.created を書く → ワーカーが通知・Webhook を送る
  ⑧ 支払い期限切れ処理のジョブを予約
  どこかで失敗すれば全部ロールバックされる（在庫だけ減ったまま、などが起きない）。
"""
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg

from app.api.deps import Actor, ShopContext
from app.api.pagination import decode_cursor, paginate, parse_dt
from app.api.sql import Where
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra import jobs
from app.infra.audit import audit
from app.infra.metrics import ORDERS_CREATED
from app.infra.outbox import add_event
from app.modules.inventory import service as inventory
from app.modules.orders import pricing
from app.modules.orders.state import transition

logger = logging.getLogger(__name__)

ORDER_COLS = """o.id, o.order_number, o.checkout_id, o.user_id, o.shop_id, s.name AS shop_name, o.status, o.subtotal,
                o.discount, o.shipping_fee, o.tax, o.total, o.shipping_address, o.coupon_id, o.version, o.created_at,
                o.paid_at, o.shipped_at, o.delivered_at, o.cancelled_at"""


# ---------------------------------------------------------------- 価格計算（プレビューとチェックアウトで共通）
async def _cart_lines(conn: asyncpg.Connection, user_id: int) -> list[asyncpg.Record]:
    return await conn.fetch(
        """
        SELECT ci.variant_id, ci.quantity, v.sku, v.name AS variant_name, v.price, p.id AS product_id, p.name AS product_name,
               s.id AS shop_id, s.name AS shop_name,
               (v.is_active AND p.status = 'published' AND p.deleted_at IS NULL AND s.status = 'active') AS purchasable
        FROM cart_items ci
        JOIN product_variants v ON v.id = ci.variant_id
        JOIN products p ON p.id = v.product_id
        JOIN shops s ON s.id = p.shop_id
        WHERE ci.user_id = $1 ORDER BY s.id, v.id
        """,
        user_id,
    )


async def _load_coupons(conn: asyncpg.Connection, codes: list[str], lock: bool) -> dict[int, dict]:
    """クーポンコード → {shop_id: coupon}。lock=True なら FOR UPDATE（同時利用で上限を超えないように）。"""
    if not codes:
        return {}
    rows = await conn.fetch(
        f"SELECT * FROM coupons WHERE code = ANY($1::citext[]) ORDER BY id {'FOR UPDATE' if lock else ''}",
        [c.strip() for c in codes],
    )
    found = {r["code"].upper() for r in rows}
    missing = [c for c in codes if c.strip().upper() not in found]
    if missing:
        raise AppError(ErrorCode.COUPON_NOT_FOUND, details=[{"code": c} for c in missing])
    by_shop: dict[int, dict] = {}
    for r in rows:
        if r["shop_id"] in by_shop:
            raise AppError(ErrorCode.COUPON_INVALID, "1 つのショップに使えるクーポンは 1 枚までです。")
        by_shop[r["shop_id"]] = dict(r)
    return by_shop


async def _price(conn: asyncpg.Connection, user_id: int, coupon_codes: list[str], lock: bool):
    lines = await _cart_lines(conn, user_id)
    if not lines:
        raise AppError(ErrorCode.CART_EMPTY)
    bad = [{"variant_id": r["variant_id"], "product_name": r["product_name"]} for r in lines if not r["purchasable"]]
    if bad:
        raise AppError(ErrorCode.PRODUCT_NOT_PURCHASABLE, details=bad)

    groups: dict[int, dict[str, Any]] = {}
    for r in lines:
        g = groups.setdefault(r["shop_id"], {"shop_id": r["shop_id"], "shop_name": r["shop_name"], "lines": [], "subtotal": 0})
        g["lines"].append(r)
        g["subtotal"] += r["price"] * r["quantity"]

    coupons = await _load_coupons(conn, coupon_codes, lock)
    unknown_shop = [c["code"] for sid, c in coupons.items() if sid not in groups]
    if unknown_shop:
        raise AppError(ErrorCode.COUPON_INVALID, "カートにない商品のショップのクーポンです。", details=[{"code": c} for c in unknown_shop])

    s = get_settings()
    for sid, g in groups.items():
        coupon = coupons.get(sid)
        if coupon:
            used = await conn.fetchval("SELECT COUNT(*) FROM coupon_redemptions WHERE coupon_id = $1 AND user_id = $2",
                                       coupon["id"], user_id)
            pricing.validate_coupon(coupon, shop_id=sid, subtotal=g["subtotal"], user_redemptions=used)
        g["coupon"] = coupon
        g["amounts"] = pricing.calculate(g["subtotal"], coupon, free_shipping_threshold=s.free_shipping_threshold,
                                         shipping_fee=s.shipping_fee, tax_rate_percent=s.tax_rate_percent)
    return list(groups.values())


async def preview(conn: asyncpg.Connection, user: Actor, coupon_codes: list[str]) -> dict:
    groups = await _price(conn, user.user_id, coupon_codes, lock=False)
    shops = [{"shop_id": g["shop_id"], "shop_name": g["shop_name"], "subtotal": g["amounts"].subtotal,
              "discount": g["amounts"].discount, "shipping_fee": g["amounts"].shipping_fee, "tax": g["amounts"].tax,
              "total": g["amounts"].total, "coupon_code": g["coupon"]["code"] if g["coupon"] else None} for g in groups]
    return {"shops": shops, "total": sum(x["total"] for x in shops)}


# ---------------------------------------------------------------- チェックアウト
async def checkout(conn: asyncpg.Connection, user: Actor, address_id: int, coupon_codes: list[str]) -> dict:
    s = get_settings()
    if not await conn.fetchval("SELECT email_verified_at IS NOT NULL FROM users WHERE id = $1", user.user_id):
        raise AppError(ErrorCode.AUTH_EMAIL_NOT_VERIFIED)
    address = await conn.fetchrow(
        "SELECT name, postal_code, prefecture, city, line1, line2, phone FROM addresses WHERE id = $1 AND user_id = $2",
        address_id, user.user_id,
    )
    if address is None:
        raise AppError(ErrorCode.ADDRESS_NOT_FOUND)

    checkout_id = uuid.uuid4()
    async with conn.transaction():
        groups = await _price(conn, user.user_id, coupon_codes, lock=True)
        all_items: dict[int, int] = {}
        for g in groups:
            for line in g["lines"]:
                all_items[line["variant_id"]] = all_items.get(line["variant_id"], 0) + line["quantity"]
        await inventory.reserve(conn, all_items, "checkout", checkout_id)

        total = sum(g["amounts"].total for g in groups)
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=s.checkout_expire_minutes)
        await conn.execute(
            "INSERT INTO checkouts (id, user_id, total_amount, shipping_address, expires_at) VALUES ($1, $2, $3, $4, $5)",
            checkout_id, user.user_id, total, dict(address), expires_at,
        )
        for g in groups:
            a: pricing.Amounts = g["amounts"]
            order = await conn.fetchrow(
                """
                INSERT INTO orders (order_number, checkout_id, user_id, shop_id, subtotal, discount, shipping_fee, tax, total,
                                    coupon_id, shipping_address)
                VALUES ('ORD-' || to_char(now(), 'YYYYMMDD') || '-' || nextval('order_number_seq'),
                        $1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                RETURNING id, order_number, shop_id, user_id, total, status
                """,
                checkout_id, user.user_id, g["shop_id"], a.subtotal, a.discount, a.shipping_fee, a.tax, a.total,
                g["coupon"]["id"] if g["coupon"] else None, dict(address),
            )
            # executemany: 明細を一括 INSERT
            await conn.executemany(
                """INSERT INTO order_items (order_id, variant_id, product_id, product_name, variant_name, sku, unit_price, quantity, line_total)
                   VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)""",
                [(order["id"], ln["variant_id"], ln["product_id"], ln["product_name"], ln["variant_name"], ln["sku"],
                  ln["price"], ln["quantity"], ln["price"] * ln["quantity"]) for ln in g["lines"]],
            )
            await conn.execute("INSERT INTO order_status_history (order_id, to_status, actor_id) VALUES ($1, 'pending_payment', $2)",
                               order["id"], user.user_id)
            if g["coupon"]:
                # 条件付き UPDATE で上限超えを防ぐ（ロック済みだが、CHECK 制約と二重の防御）
                ok = await conn.fetchval(
                    "UPDATE coupons SET used_count = used_count + 1 WHERE id = $1 AND (usage_limit IS NULL OR used_count < usage_limit) RETURNING 1",
                    g["coupon"]["id"],
                )
                if not ok:
                    raise AppError(ErrorCode.COUPON_INVALID, "クーポンの利用上限に達しました。")
                await conn.execute("INSERT INTO coupon_redemptions (coupon_id, user_id, order_id) VALUES ($1, $2, $3)",
                                   g["coupon"]["id"], user.user_id, order["id"])
            await add_event(conn, "order.created", "order", order["id"], {
                "order_id": order["id"], "order_number": order["order_number"], "shop_id": order["shop_id"],
                "user_id": user.user_id, "total": order["total"]})
            ORDERS_CREATED.inc()
        await conn.execute("DELETE FROM cart_items WHERE user_id = $1", user.user_id)
        # 期限が来たら未払いチェックアウトを失効させるジョブを予約（定期スイープでも拾うので二重の保険）
        await jobs.enqueue(conn, "checkout.expire", {"checkout_id": str(checkout_id)},
                           delay_seconds=s.checkout_expire_minutes * 60 + 5, dedupe_key=f"checkout-expire:{checkout_id}")
        await audit(conn, "checkout.created", actor_id=user.user_id, ip=user.ip, target_type="checkout",
                    target_id=checkout_id, detail={"total": total})
    return await get_checkout(conn, user.user_id, checkout_id)


async def get_checkout(conn: asyncpg.Connection, user_id: int, checkout_id: uuid.UUID) -> dict:
    row = await conn.fetchrow(
        "SELECT id, status, total_amount, expires_at, created_at FROM checkouts WHERE id = $1 AND user_id = $2", checkout_id, user_id
    )
    if row is None:
        raise AppError(ErrorCode.CHECKOUT_NOT_FOUND)
    ids = await conn.fetch("SELECT id FROM orders WHERE checkout_id = $1 ORDER BY id", checkout_id)
    return {**dict(row), "orders": [await order_detail(conn, r["id"]) for r in ids]}


# ---------------------------------------------------------------- 参照
async def order_detail(conn: asyncpg.Connection, order_id: int) -> dict:
    row = await conn.fetchrow(f"SELECT {ORDER_COLS} FROM orders o JOIN shops s ON s.id = o.shop_id WHERE o.id = $1", order_id)
    if row is None:
        raise AppError(ErrorCode.ORDER_NOT_FOUND)
    items = await conn.fetch("SELECT * FROM order_items WHERE order_id = $1 ORDER BY id", order_id)
    history = await conn.fetch("SELECT from_status, to_status, note, created_at FROM order_status_history WHERE order_id = $1 ORDER BY id", order_id)
    shipment = await conn.fetchrow("SELECT carrier, tracking_number, shipped_at, delivered_at FROM shipments WHERE order_id = $1", order_id)
    return {**dict(row), "items": [dict(i) for i in items], "history": [dict(h) for h in history],
            "shipment": dict(shipment) if shipment else None}


async def get_my_order(conn: asyncpg.Connection, user_id: int, order_id: int) -> dict:
    if not await conn.fetchval("SELECT 1 FROM orders WHERE id = $1 AND user_id = $2", order_id, user_id):
        raise AppError(ErrorCode.ORDER_NOT_FOUND)
    return await order_detail(conn, order_id)


async def get_shop_order(conn: asyncpg.Connection, shop_id: int, order_id: int) -> dict:
    if not await conn.fetchval("SELECT 1 FROM orders WHERE id = $1 AND shop_id = $2", order_id, shop_id):
        raise AppError(ErrorCode.ORDER_NOT_FOUND)
    return await order_detail(conn, order_id)


async def list_orders(conn: asyncpg.Connection, *, user_id: int | None = None, shop_id: int | None = None,
                      status: str | None, cursor: str | None, limit: int) -> tuple[list[dict], str | None]:
    """カーソル方式のページング: (created_at, id) が前ページ最後の行より「小さい」行を取る。"""
    w = Where()
    if user_id is not None:
        w.add("o.user_id = {}", user_id)
    if shop_id is not None:
        w.add("o.shop_id = {}", shop_id)
    if status:
        w.add("o.status = {}", status)
    c = decode_cursor(cursor, {"created_at", "id"})
    if c:
        w.add("(o.created_at, o.id) < ({}, {})", parse_dt(c["created_at"]), int(c["id"]))
    lim = w.param(limit + 1)
    rows = await conn.fetch(
        f"""SELECT o.id, o.order_number, o.shop_id, s.name AS shop_name, o.status, o.total, o.created_at,
                   (SELECT COALESCE(SUM(quantity), 0) FROM order_items WHERE order_id = o.id) AS item_count
            FROM orders o JOIN shops s ON s.id = o.shop_id
            WHERE {w.sql} ORDER BY o.created_at DESC, o.id DESC LIMIT {lim}""",
        *w.params,
    )
    return paginate([dict(r) for r in rows], limit, ["created_at", "id"])


# ---------------------------------------------------------------- キャンセル・返金
async def _items_of(conn: asyncpg.Connection, order_id: int) -> dict[int, int]:
    rows = await conn.fetch("SELECT variant_id, SUM(quantity) AS q FROM order_items WHERE order_id = $1 GROUP BY variant_id", order_id)
    return {r["variant_id"]: int(r["q"]) for r in rows}


async def _refund(conn: asyncpg.Connection, order: asyncpg.Record, reason: str) -> None:
    from app.modules.payments.service import refund_order_payment

    await refund_order_payment(conn, order, reason)
    await inventory.restock(conn, await _items_of(conn, order["id"]), "order", order["id"])


async def cancel_by_customer(conn: asyncpg.Connection, user: Actor, order_id: int, reason: str) -> dict:
    async with conn.transaction():
        order = await conn.fetchrow("SELECT * FROM orders WHERE id = $1 AND user_id = $2 FOR UPDATE", order_id, user.user_id)
        if order is None:
            raise AppError(ErrorCode.ORDER_NOT_FOUND)
        if order["status"] == "pending_payment":
            await transition(conn, order, "cancelled", actor_id=user.user_id, note=reason)
            await inventory.release(conn, await _items_of(conn, order_id), "order", order_id)
            # 同じチェックアウトの注文がすべてキャンセルされたら、チェックアウトもキャンセル
            await conn.execute(
                """UPDATE checkouts SET status = 'cancelled' WHERE id = $1 AND status = 'pending_payment'
                   AND NOT EXISTS (SELECT 1 FROM orders WHERE checkout_id = $1 AND status <> 'cancelled')""",
                order["checkout_id"],
            )
        elif order["status"] == "paid":  # 発送準備前なら顧客がキャンセル可能（返金）
            await transition(conn, order, "refunded", actor_id=user.user_id, note=reason)
            await _refund(conn, order, reason or "customer_cancel")
        else:
            raise AppError(ErrorCode.ORDER_INVALID_TRANSITION, "発送準備に入った注文はキャンセルできません。ショップへお問い合わせください。")
        await audit(conn, "order.cancelled", actor_id=user.user_id, ip=user.ip, target_type="order", target_id=order_id)
    return await order_detail(conn, order_id)


# ---------------------------------------------------------------- 出店者の操作
async def shop_transition(conn: asyncpg.Connection, ctx: ShopContext, order_id: int, to: str, *,
                          carrier: str | None = None, tracking: str | None = None, note: str = "") -> dict:
    async with conn.transaction():
        order = await conn.fetchrow("SELECT * FROM orders WHERE id = $1 AND shop_id = $2 FOR UPDATE", order_id, ctx.shop_id)
        if order is None:
            raise AppError(ErrorCode.ORDER_NOT_FOUND)
        await transition(conn, order, to, actor_id=ctx.actor.id_for_audit, note=note)
        if to == "shipped":
            await conn.execute("INSERT INTO shipments (order_id, carrier, tracking_number) VALUES ($1, $2, $3)",
                               order_id, carrier, tracking)
        elif to == "delivered":
            await conn.execute("UPDATE shipments SET delivered_at = now() WHERE order_id = $1", order_id)
        elif to == "refunded":
            await _refund(conn, order, note or "shop_refund")
        await audit(conn, f"order.{to}", actor_id=ctx.actor.id_for_audit, actor_type=ctx.actor.kind,
                    shop_id=ctx.shop_id, target_type="order", target_id=order_id)
    return await order_detail(conn, order_id)


# ---------------------------------------------------------------- 支払い期限切れ
async def expire_checkout(conn: asyncpg.Connection, checkout_id: uuid.UUID) -> bool:
    """未払いのまま期限を過ぎたチェックアウトを失効させ、在庫確保を解放する。"""
    async with conn.transaction():
        co = await conn.fetchrow(
            "SELECT id FROM checkouts WHERE id = $1 AND status = 'pending_payment' AND expires_at <= now() FOR UPDATE SKIP LOCKED",
            checkout_id,
        )
        if co is None:
            return False
        await conn.execute("UPDATE checkouts SET status = 'expired' WHERE id = $1", checkout_id)
        await conn.execute(
            "UPDATE payment_intents SET status = 'cancelled' WHERE checkout_id = $1 AND status = 'requires_payment'", checkout_id
        )
        for order in await conn.fetch("SELECT * FROM orders WHERE checkout_id = $1 AND status = 'pending_payment' FOR UPDATE", checkout_id):
            await transition(conn, order, "cancelled", actor_id=None, note="支払い期限切れ")
            await inventory.release(conn, await _items_of(conn, order["id"]), "order", order["id"])
    return True


@jobs.job_handler("checkout.expire")
async def _expire_job(conn: asyncpg.Connection, payload: dict[str, Any]) -> None:
    await expire_checkout(conn, uuid.UUID(payload["checkout_id"]))


async def sweep_expired_checkouts(pool: asyncpg.Pool) -> int:
    """定期実行: ジョブが何らかの理由で失われても、期限切れを確実に処理する（保険）。"""
    ids = await pool.fetch("SELECT id FROM checkouts WHERE status = 'pending_payment' AND expires_at <= now() LIMIT 100")
    n = 0
    async with pool.acquire() as conn:
        for r in ids:
            n += await expire_checkout(conn, r["id"])
    return n
