"""
購入フローのテスト。EC の心臓部。

- 正常系: カート → 注文確定 → 決済 → Webhook → 支払い済み → 在庫確定 → 通知/メール
- 冪等性: 同じ Idempotency-Key で再送しても 1 件しか注文されない
- 並行性: 在庫 1 個に 5 人が同時に注文 → 成功は 1 人だけ（売り越ししない）
- 状態遷移・キャンセル・返金・支払い期限切れ・期限後の入金（自動返金）
- Webhook の署名検証・重複排除
"""
import asyncio
import json
import uuid
from datetime import date

import pytest

from app.core import security
from app.core.config import get_settings
from app.infra.db import get_pool
from app.infra.mailer import get_mailer
from tests.conftest import (
    checkout,
    make_address,
    make_product,
    make_shop,
    make_user,
    pay,
    process_all,
)

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def _setup(client, stock=10, price=1000):
    _, owner = await make_user(client, "owner@example.com")
    shop = await make_shop(client, owner)
    p = await make_product(client, owner, shop["id"], price=price, stock=stock)
    _, buyer = await make_user(client, "buyer@example.com", "Buyer")
    addr = await make_address(client, buyer)
    return owner, shop, p, buyer, addr


async def _stock(variant_id: int) -> tuple[int, int]:
    r = await get_pool().fetchrow("SELECT on_hand, reserved FROM inventory WHERE variant_id = $1", variant_id)
    return r["on_hand"], r["reserved"]


async def test_full_purchase_flow(client, external):
    owner, shop, p, buyer, addr = await _setup(client)
    vid = p["variants"][0]["id"]
    await client.put(f"/api/v1/cart/items/{vid}", headers=buyer, json={"quantity": 3})
    cart = (await client.get("/api/v1/cart", headers=buyer)).json()
    assert cart["subtotal"] == 3000 and not cart["has_problems"]

    preview = (await client.post("/api/v1/checkout/preview", headers=buyer, json={"address_id": addr})).json()
    assert preview["total"] == 3000 + 500 + 350  # 送料 500 + 税 10%

    r = await checkout(client, buyer, addr)
    assert r.status_code == 201, r.text
    co = r.json()
    order = co["orders"][0]
    assert order["status"] == "pending_payment" and order["total"] == 3850
    assert order["order_number"].startswith("ORD-")
    assert await _stock(vid) == (10, 3)  # 確保（reserved）だけされる
    assert (await client.get("/api/v1/cart", headers=buyer)).json()["item_count"] == 0

    await pay(client, buyer, co["id"])
    o = (await client.get(f"/api/v1/orders/{order['id']}", headers=buyer)).json()
    assert o["status"] == "paid"
    assert [h["to_status"] for h in o["history"]] == ["pending_payment", "paid"]
    assert await _stock(vid) == (7, 0)  # 支払い完了で在庫が確定

    # イベント駆動で通知とメールが届いている
    notes = (await client.get("/api/v1/notifications", headers=buyer)).json()
    assert "order.paid" in [n["type"] for n in notes["items"]] and notes["unread_count"] >= 1
    owner_notes = (await client.get("/api/v1/notifications", headers=owner)).json()
    assert {"order.created", "order.paid"} <= {n["type"] for n in owner_notes["items"]}
    assert any("ご注文確認" in m.subject for m in get_mailer().outbox)

    # 出店者: 発送 → 配達完了 → 購入者がレビュー可能に
    base = f"/api/v1/shops/{shop['id']}/orders/{order['id']}"
    assert (await client.post(f"{base}/ship", headers=owner, json={"carrier": "ヤマト", "tracking_number": "1234-5678"})).json()["status"] == "shipped"
    assert (await client.post(f"{base}/deliver", headers=owner)).json()["status"] == "delivered"
    r = await client.post(f"/api/v1/products/{p['id']}/reviews", headers=buyer, json={"rating": 4, "title": "良い"})
    assert r.status_code == 201
    detail = (await client.get(f"/api/v1/products/{p['id']}")).json()
    assert detail["rating_count"] == 1 and float(detail["rating_avg"]) == 4.0


async def test_idempotent_checkout(client):
    _, _, p, buyer, addr = await _setup(client)
    await client.put(f"/api/v1/cart/items/{p['variants'][0]['id']}", headers=buyer, json={"quantity": 1})
    key = str(uuid.uuid4())
    r1 = await checkout(client, buyer, addr, key=key)
    r2 = await checkout(client, buyer, addr, key=key)  # 通信が切れたので再送した
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["id"] == r2.json()["id"]
    assert r1.headers["idempotent-replayed"] == "false" and r2.headers["idempotent-replayed"] == "true"
    assert await get_pool().fetchval("SELECT COUNT(*) FROM orders") == 1
    # 同じキーで中身が違う → クライアントのバグとして拒否
    r3 = await client.post("/api/v1/checkout", headers={**buyer, "Idempotency-Key": key}, json={"address_id": addr, "coupon_codes": ["X"]})
    assert r3.json()["error"]["code"] == "IDEMPOTENCY_KEY_MISMATCH"
    # キーなしは拒否
    r4 = await client.post("/api/v1/checkout", headers=buyer, json={"address_id": addr})
    assert r4.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


async def test_concurrent_checkout_never_oversells(client):
    """在庫 1 個に 5 人が同時に注文。条件付き UPDATE のおかげで成功するのは 1 人だけ。"""
    _, owner = await make_user(client, "owner@example.com")
    shop = await make_shop(client, owner)
    p = await make_product(client, owner, shop["id"], stock=1)
    vid = p["variants"][0]["id"]
    buyers = []
    for i in range(5):
        _, h = await make_user(client, f"b{i}@example.com")
        addr = await make_address(client, h)
        await client.put(f"/api/v1/cart/items/{vid}", headers=h, json={"quantity": 1})
        buyers.append((h, addr))

    results = await asyncio.gather(*[checkout(client, h, a) for h, a in buyers])
    codes = sorted(r.status_code for r in results)
    assert codes == [201, 409, 409, 409, 409]
    failed = [r.json() for r in results if r.status_code == 409]
    assert all(f["error"]["code"] == "INSUFFICIENT_STOCK" for f in failed)
    assert failed[0]["error"]["details"][0]["available"] == 0
    assert await _stock(vid) == (1, 1)


async def test_coupon_applies_and_usage_limit(client):
    owner, shop, p, buyer, addr = await _setup(client, price=6000)
    await client.post(f"/api/v1/shops/{shop['id']}/coupons", headers=owner,
                      json={"code": "WELCOME20", "kind": "percent", "value": 20, "max_discount": 1000, "usage_limit": 1})
    vid = p["variants"][0]["id"]
    await client.put(f"/api/v1/cart/items/{vid}", headers=buyer, json={"quantity": 1})
    r = await checkout(client, buyer, addr, ["welcome20"])  # 大文字小文字は区別しない（citext）
    o = r.json()["orders"][0]
    assert (o["subtotal"], o["discount"], o["shipping_fee"]) == (6000, 1000, 0)  # 上限 1000 円、5000 円以上で送料無料
    # 上限 1 回なので、別の人は使えない
    _, b2 = await make_user(client, "b2@example.com")
    a2 = await make_address(client, b2)
    await client.put(f"/api/v1/cart/items/{vid}", headers=b2, json={"quantity": 1})
    r = await checkout(client, b2, a2, ["WELCOME20"])
    assert r.json()["error"]["code"] == "COUPON_INVALID"
    assert r.json()["error"]["details"][0]["reason"] == "usage_limit"


async def test_cancel_pending_releases_stock(client):
    _, _, p, buyer, addr = await _setup(client)
    vid = p["variants"][0]["id"]
    await client.put(f"/api/v1/cart/items/{vid}", headers=buyer, json={"quantity": 2})
    order = (await checkout(client, buyer, addr)).json()["orders"][0]
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=buyer, json={"reason": "間違えた"})
    assert r.json()["status"] == "cancelled"
    assert await _stock(vid) == (10, 0)
    # キャンセル済みはもう一度キャンセルできない（ステートマシン）
    r = await client.post(f"/api/v1/orders/{order['id']}/cancel", headers=buyer, json={})
    assert r.json()["error"]["code"] == "ORDER_INVALID_TRANSITION"


async def test_cancel_after_payment_refunds_and_restocks(client):
    owner, shop, p, buyer, addr = await _setup(client)
    vid = p["variants"][0]["id"]
    await client.put(f"/api/v1/cart/items/{vid}", headers=buyer, json={"quantity": 2})
    co = (await checkout(client, buyer, addr)).json()
    await pay(client, buyer, co["id"])
    oid = co["orders"][0]["id"]
    r = await client.post(f"/api/v1/orders/{oid}/cancel", headers=buyer, json={"reason": "不要になった"})
    assert r.json()["status"] == "refunded"
    assert await _stock(vid) == (10, 0)
    assert await get_pool().fetchval("SELECT amount FROM refunds WHERE order_id = $1", oid) == co["total_amount"]
    # 発送済みはキャンセル不可
    await client.put(f"/api/v1/cart/items/{vid}", headers=buyer, json={"quantity": 1})
    co2 = (await checkout(client, buyer, addr)).json()
    await pay(client, buyer, co2["id"])
    o2 = co2["orders"][0]["id"]
    await client.post(f"/api/v1/shops/{shop['id']}/orders/{o2}/ship", headers=owner, json={"carrier": "佐川", "tracking_number": "ABCD1234"})
    r = await client.post(f"/api/v1/orders/{o2}/cancel", headers=buyer, json={})
    assert r.json()["error"]["code"] == "ORDER_INVALID_TRANSITION"


async def test_checkout_expiry_releases_stock_and_late_payment_is_refunded(client):
    _, _, p, buyer, addr = await _setup(client)
    vid = p["variants"][0]["id"]
    await client.put(f"/api/v1/cart/items/{vid}", headers=buyer, json={"quantity": 4})
    co = (await checkout(client, buyer, addr)).json()
    pay_res = (await client.post(f"/api/v1/checkouts/{co['id']}/pay", headers=buyer)).json()

    # 時間を進めた代わりに期限を過去にし、期限切れジョブを実行
    await get_pool().execute("UPDATE checkouts SET expires_at = now() - interval '1 minute' WHERE id = $1", uuid.UUID(co["id"]))
    await get_pool().execute("UPDATE jobs SET run_at = now() WHERE type = 'checkout.expire'")
    await process_all()
    assert (await client.get(f"/api/v1/checkouts/{co['id']}", headers=buyer)).json()["status"] == "expired"
    assert await _stock(vid) == (10, 0)

    # 期限切れ直後に決済サービスから「支払い成功」が届いた → 自動返金
    ref = pay_res["redirect_url"].rsplit("/", 1)[-1]
    await client.post(f"/api/v1/mockpay/{ref}/complete", json={"result": "succeeded"})
    await process_all()
    status = await get_pool().fetchval("SELECT status FROM payment_intents WHERE provider_ref = $1", ref)
    assert status == "refunded"
    notes = (await client.get("/api/v1/notifications", headers=buyer)).json()["items"]
    assert any(n["type"] == "payment.auto_refunded" for n in notes)


async def test_payment_webhook_signature_and_dedup(client):
    _, _, p, buyer, addr = await _setup(client)
    await client.put(f"/api/v1/cart/items/{p['variants'][0]['id']}", headers=buyer, json={"quantity": 1})
    co = (await checkout(client, buyer, addr)).json()
    ref = (await client.post(f"/api/v1/checkouts/{co['id']}/pay", headers=buyer)).json()["redirect_url"].rsplit("/", 1)[-1]
    body = json.dumps({"id": "evt_1", "type": "payment.succeeded", "data": {"provider_ref": ref, "amount": co["total_amount"]}}).encode()
    url = "/api/v1/payments/webhooks/mockpay"

    # 署名なし・偽の署名・古いタイムスタンプは拒否
    assert (await client.post(url, content=body)).json()["error"]["code"] == "WEBHOOK_SIGNATURE_INVALID"
    bad = security.sign_payload("wrong-secret", body)
    assert (await client.post(url, content=body, headers={"MockPay-Signature": bad})).status_code == 400
    old = security.sign_payload(get_settings().mockpay_webhook_secret, body, timestamp=1_000_000_000)
    assert (await client.post(url, content=body, headers={"MockPay-Signature": old})).status_code == 400

    sig = {"MockPay-Signature": security.sign_payload(get_settings().mockpay_webhook_secret, body)}
    assert (await client.post(url, content=body, headers=sig)).json()["result"] == "processed"
    # 同じイベントが再送されても二重処理しない
    assert (await client.post(url, content=body, headers=sig)).json()["result"] == "duplicate"
    assert await get_pool().fetchval("SELECT COUNT(*) FROM order_status_history WHERE to_status = 'paid'") == 1


async def test_multi_shop_cart_splits_orders(client):
    _, o1 = await make_user(client, "o1@example.com")
    _, o2 = await make_user(client, "o2@example.com")
    s1, s2 = await make_shop(client, o1, "shop-one"), await make_shop(client, o2, "shop-two")
    p1 = await make_product(client, o1, s1["id"], price=1000)
    p2 = await make_product(client, o2, s2["id"], price=2000)
    _, buyer = await make_user(client, "buyer@example.com")
    addr = await make_address(client, buyer)
    for p in (p1, p2):
        await client.put(f"/api/v1/cart/items/{p['variants'][0]['id']}", headers=buyer, json={"quantity": 1})
    co = (await checkout(client, buyer, addr)).json()
    assert len(co["orders"]) == 2 and co["total_amount"] == sum(o["total"] for o in co["orders"])
    # 各ショップには自分の注文しか見えない（テナント分離）
    assert len((await client.get(f"/api/v1/shops/{s1['id']}/orders", headers=o1)).json()["items"]) == 1
    other_order = next(o for o in co["orders"] if o["shop_id"] == s2["id"])
    assert (await client.get(f"/api/v1/shops/{s1['id']}/orders/{other_order['id']}", headers=o1)).status_code == 404


async def test_review_requires_delivered_purchase(client):
    _, _, p, buyer, _ = await _setup(client)
    r = await client.post(f"/api/v1/products/{p['id']}/reviews", headers=buyer, json={"rating": 5})
    assert r.json()["error"]["code"] == "REVIEW_NOT_ALLOWED"


async def test_csv_export_streams(client):
    owner, shop, p, buyer, addr = await _setup(client)
    await client.put(f"/api/v1/cart/items/{p['variants'][0]['id']}", headers=buyer, json={"quantity": 2})
    await checkout(client, buyer, addr)
    today = date.today().isoformat()
    r = await client.get(f"/api/v1/shops/{shop['id']}/orders/export.csv", headers=owner, params={"date_from": today, "date_to": today})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.lstrip("\ufeff").strip().splitlines()
    assert lines[0].startswith("order_number") and len(lines) == 2 and "x2" in lines[1]
