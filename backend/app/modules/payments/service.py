"""
決済（外部の決済代行サービスとの連携）。

【実際の決済サービス（Stripe 等）との連携の流れ】
  ① API: 決済を作成（payment_intent）→ 決済ページの URL を返す
  ② ユーザー: 決済サービスのページでカード入力（カード情報はこちらのサーバーを通らない＝PCI DSS 対策）
  ③ 決済サービス → こちらの Webhook: 「支払い成功」を署名付きで通知
  ④ Webhook: 署名検証 → 重複チェック → 注文を「支払い済み」に

【重要】支払い完了の判定は ③ の Webhook で行う。
  ブラウザのリダイレクト（「完了画面に戻ってきた」）は、ユーザーがタブを閉じれば届かないし、URL を直接叩けば偽装できる。

開発用に「MockPay」という決済サービスのモックを内蔵している（/api/v1/mockpay/*）。
"""
import json
import logging
import secrets
import uuid
from typing import Any

import asyncpg

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra import jobs
from app.infra.http import http_client
from app.infra.metrics import PAYMENTS
from app.infra.outbox import add_event
from app.infra.redis import get_redis
from app.modules.inventory import service as inventory
from app.modules.orders.state import transition

logger = logging.getLogger(__name__)
PROVIDER = "mockpay"


async def create_payment(conn: asyncpg.Connection, user_id: int, checkout_id: uuid.UUID) -> dict:
    async with conn.transaction():
        co = await conn.fetchrow(
            "SELECT id, status, total_amount, expires_at > now() AS alive FROM checkouts WHERE id = $1 AND user_id = $2 FOR UPDATE",
            checkout_id, user_id,
        )
        if co is None:
            raise AppError(ErrorCode.CHECKOUT_NOT_FOUND)
        if co["status"] != "pending_payment" or not co["alive"]:
            raise AppError(ErrorCode.CHECKOUT_NOT_PAYABLE, details=[{"status": co["status"]}])
        existing = await conn.fetchrow(
            "SELECT id, provider_ref, amount, status FROM payment_intents WHERE checkout_id = $1 AND status = 'requires_payment'",
            checkout_id,
        )
        if existing is None:
            ref = f"mp_{secrets.token_hex(12)}"
            existing = await conn.fetchrow(
                "INSERT INTO payment_intents (id, checkout_id, provider, provider_ref, amount) VALUES ($1, $2, $3, $4, $5) "
                "RETURNING id, provider_ref, amount, status",
                uuid.uuid4(), checkout_id, PROVIDER, ref, co["total_amount"],
            )
            # 「外部の決済サービス側」の状態として Redis に保存（本物なら Stripe 側に存在するデータ）
            await get_redis().set(f"mockpay:{ref}", json.dumps({"amount": co["total_amount"], "status": "open"}), ex=86400)
    return {"payment_intent_id": existing["id"], "provider": PROVIDER, "amount": existing["amount"],
            "status": existing["status"], "redirect_url": f"{get_settings().public_base_url}/mockpay/{existing['provider_ref']}"}


# ---------------------------------------------------------------- MockPay（外部サービスの真似）
async def mockpay_get(ref: str) -> dict:
    raw = await get_redis().get(f"mockpay:{ref}")
    if not raw:
        raise AppError(ErrorCode.PAYMENT_NOT_FOUND)
    return {"ref": ref, **json.loads(raw)}


async def mockpay_complete(conn: asyncpg.Connection, ref: str, succeed: bool) -> dict:
    data = await mockpay_get(ref)
    if data["status"] != "open":
        raise AppError(ErrorCode.CHECKOUT_NOT_PAYABLE, "この決済は既に処理されています。")
    data["status"] = "succeeded" if succeed else "failed"
    await get_redis().set(f"mockpay:{ref}", json.dumps({k: v for k, v in data.items() if k != "ref"}), ex=86400)
    event = {"id": f"evt_{secrets.token_hex(12)}", "type": f"payment.{data['status']}",
             "data": {"provider_ref": ref, "amount": data["amount"]}}
    # 決済サービスから Webhook が飛んでくる、を再現（ジョブで HTTP POST する）
    await jobs.enqueue(conn, "mockpay.send_webhook", {"event": event}, max_attempts=8)
    return {"ref": ref, "status": data["status"]}


@jobs.job_handler("mockpay.send_webhook")
async def _send_mockpay_webhook(conn: asyncpg.Connection, payload: dict[str, Any]) -> None:
    s = get_settings()
    body = json.dumps(payload["event"]).encode()
    async with http_client() as client:
        r = await client.post(f"{s.api_base_url}/api/v1/payments/webhooks/mockpay", content=body, headers={
            "Content-Type": "application/json", "MockPay-Signature": security.sign_payload(s.mockpay_webhook_secret, body)})
    if r.status_code >= 300:  # 失敗したら例外 → ジョブが指数バックオフで再送（決済サービスも同様に再送してくる）
        raise RuntimeError(f"webhook returned {r.status_code}")


# ---------------------------------------------------------------- Webhook 受信
async def handle_webhook(conn: asyncpg.Connection, body: bytes, signature: str | None) -> str:
    security.verify_signature(get_settings().mockpay_webhook_secret, body, signature)  # ① 署名検証
    try:
        event = json.loads(body)
        event_id, etype, ref, amount = event["id"], event["type"], event["data"]["provider_ref"], int(event["data"]["amount"])
    except (ValueError, KeyError, TypeError):
        raise AppError(ErrorCode.BAD_REQUEST, "Webhook の形式が不正です。")

    async with conn.transaction():
        # ② 重複排除: 決済サービスは「少なくとも 1 回」届ける（＝同じ通知が複数回来うる）ので、イベント ID で弾く
        inserted = await conn.fetchval(
            "INSERT INTO payment_events (id, provider, type, payload) VALUES ($1, $2, $3, $4) ON CONFLICT (id) DO NOTHING RETURNING id",
            event_id, PROVIDER, etype, event,
        )
        if inserted is None:
            return "duplicate"
        intent = await conn.fetchrow("SELECT * FROM payment_intents WHERE provider_ref = $1 FOR UPDATE", ref)
        if intent is None:
            logger.warning("webhook for unknown payment", extra={"extra_fields": {"ref": ref}})
            return "ignored"
        if amount != intent["amount"]:  # ③ 金額の一致確認（改ざん・バグの検知）
            logger.error("payment amount mismatch", extra={"extra_fields": {"ref": ref, "expected": intent["amount"], "got": amount}})
            return "ignored"
        if etype == "payment.failed":
            await conn.execute("UPDATE payment_intents SET status = 'failed' WHERE id = $1 AND status = 'requires_payment'", intent["id"])
            PAYMENTS.labels(result="failed").inc()
            return "processed"
        # cancelled（期限切れで取り消し済み）でも、決済サービス側でお金が動いたなら受け止めて返金する必要がある
        if etype != "payment.succeeded" or intent["status"] not in ("requires_payment", "cancelled"):
            return "ignored"

        await conn.execute("UPDATE payment_intents SET status = 'succeeded' WHERE id = $1", intent["id"])
        co = await conn.fetchrow("SELECT id, status FROM checkouts WHERE id = $1 FOR UPDATE", intent["checkout_id"])
        orders = await conn.fetch("SELECT * FROM orders WHERE checkout_id = $1 ORDER BY id FOR UPDATE", co["id"])
        if co["status"] != "pending_payment":
            # 支払い期限切れの直後にお金だけ届いた、という現実に起こるケース → 自動返金して整合性を保つ
            await conn.execute("UPDATE payment_intents SET status = 'refunded' WHERE id = $1", intent["id"])
            await add_event(conn, "payment.auto_refunded", "checkout", co["id"], {"checkout_id": str(co["id"]), "amount": amount})
            PAYMENTS.labels(result="auto_refunded").inc()
            return "refunded_late_payment"
        await conn.execute("UPDATE checkouts SET status = 'paid' WHERE id = $1", co["id"])
        for order in orders:
            if order["status"] != "pending_payment":
                continue
            await transition(conn, order, "paid", actor_id=None, note="決済完了")
            items = await conn.fetch("SELECT variant_id, SUM(quantity) AS q FROM order_items WHERE order_id = $1 GROUP BY variant_id", order["id"])
            await inventory.commit(conn, {r["variant_id"]: int(r["q"]) for r in items}, "order", order["id"])
        PAYMENTS.labels(result="succeeded").inc()
    return "processed"


async def refund_order_payment(conn: asyncpg.Connection, order: asyncpg.Record, reason: str) -> None:
    """注文単位の返金（本物なら決済サービスの返金 API を呼ぶ。ここでは記録のみ）。"""
    intent = await conn.fetchrow(
        "SELECT id FROM payment_intents WHERE checkout_id = $1 AND status IN ('succeeded', 'refunded') ORDER BY created_at DESC LIMIT 1",
        order["checkout_id"],
    )
    if intent is None:
        raise AppError(ErrorCode.PAYMENT_NOT_FOUND)
    await conn.execute("INSERT INTO refunds (order_id, payment_intent_id, amount, reason) VALUES ($1, $2, $3, $4)",
                       order["id"], intent["id"], order["total"], reason[:200])
    # チェックアウト内の全注文が返金済みなら、決済自体も refunded にする
    await conn.execute(
        """UPDATE payment_intents SET status = 'refunded' WHERE id = $1
           AND NOT EXISTS (SELECT 1 FROM orders WHERE checkout_id = $2 AND status NOT IN ('refunded', 'cancelled'))""",
        intent["id"], order["checkout_id"],
    )
