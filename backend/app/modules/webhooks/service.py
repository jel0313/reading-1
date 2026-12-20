"""
ショップ向け Webhook 送信。

【SSRF（Server-Side Request Forgery）対策】
Webhook の URL はユーザーが自由に入力できる。何もチェックしないと
  http://169.254.169.254/latest/meta-data/  （クラウドの認証情報を取得できるメタデータ API）
  http://localhost:6379/                     （社内の Redis）
のような「サーバー内部からしか届かない場所」へ、こちらのサーバーにリクエストを送らせることができてしまう。
→ ① 登録時 と ② 送信直前 の 2 回、ホスト名を DNS で引いて「プライベート IP でないこと」を確認する。
   （登録後に DNS の向き先を変える「DNS リバインディング」攻撃があるので、送信直前のチェックが重要）
→ リダイレクトは追わない（infra/http.py）

【署名】
受信側が「本当にこのマーケットプレイスからの通知か」を確かめられるよう、HMAC-SHA256 で署名する。
"""
import asyncio
import ipaddress
import json
import logging
import socket
from typing import Any
from urllib.parse import urlparse

import asyncpg

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra import jobs
from app.infra.http import http_client
from app.modules.notifications.service import notify

logger = logging.getLogger(__name__)

SUPPORTED_EVENTS = {"order.created", "order.paid", "order.shipped", "order.delivered", "order.cancelled",
                    "order.refunded", "inventory.low_stock", "product.created", "product.updated", "product.deleted", "ping"}
MAX_ATTEMPTS = 6
DISABLE_AFTER_FAILURES = 10


async def _resolve(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return list({i[4][0] for i in infos})


async def assert_safe_url(url: str) -> None:
    s = get_settings()
    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise AppError(ErrorCode.WEBHOOK_URL_NOT_ALLOWED, "http(s) の URL を指定してください。")
    if s.is_production and parsed.scheme != "https":
        raise AppError(ErrorCode.WEBHOOK_URL_NOT_ALLOWED, "本番環境では https のみ指定できます。")
    if parsed.username or parsed.password:
        raise AppError(ErrorCode.WEBHOOK_URL_NOT_ALLOWED, "URL に認証情報を含めないでください。")
    if s.webhook_allow_private_targets:
        return
    try:
        addrs = await _resolve(parsed.hostname)
    except OSError:
        raise AppError(ErrorCode.WEBHOOK_URL_NOT_ALLOWED, "ホスト名を解決できません。")
    for a in addrs:
        ip = ipaddress.ip_address(a)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise AppError(ErrorCode.WEBHOOK_URL_NOT_ALLOWED, "社内ネットワーク・ローカルのアドレスには送信できません。",
                           details=[{"resolved_ip": a}])


async def create_deliveries(conn: asyncpg.Connection, shop_id: int, event: dict[str, Any]) -> int:
    endpoints = await conn.fetch(
        "SELECT id FROM webhook_endpoints WHERE shop_id = $1 AND is_active AND $2 = ANY(events)", shop_id, event["type"]
    )
    for ep in endpoints:
        did = await conn.fetchval(
            """INSERT INTO webhook_deliveries (endpoint_id, event_id, event_type, payload) VALUES ($1, $2, $3, $4)
               ON CONFLICT (endpoint_id, event_id) DO NOTHING RETURNING id""",
            ep["id"], event["id"], event["type"], event,
        )
        if did:
            await jobs.enqueue(conn, "webhook.deliver", {"delivery_id": did}, max_attempts=MAX_ATTEMPTS)
    return len(endpoints)


@jobs.job_handler("webhook.deliver")
async def deliver(conn: asyncpg.Connection, payload: dict[str, Any]) -> None:
    d = await conn.fetchrow(
        """SELECT d.id, d.event_id, d.event_type, d.payload, d.status, d.attempts, e.id AS endpoint_id, e.url, e.secret_enc,
                  e.is_active, e.shop_id
           FROM webhook_deliveries d JOIN webhook_endpoints e ON e.id = d.endpoint_id WHERE d.id = $1""",
        payload["delivery_id"],
    )
    if d is None or d["status"] == "succeeded" or not d["is_active"]:
        return
    attempt = d["attempts"] + 1
    body = json.dumps(d["payload"], ensure_ascii=False, default=str).encode()
    status_code, error = None, None
    try:
        await assert_safe_url(d["url"])  # 送信直前にも再チェック（DNS リバインディング対策）
        async with http_client() as client:
            r = await client.post(d["url"], content=body, headers={
                "Content-Type": "application/json",
                "X-Webhook-Id": str(d["event_id"]),          # 受信側はこの ID で重複排除する
                "X-Webhook-Event": d["event_type"],
                "X-Webhook-Signature": security.sign_payload(security.decrypt(d["secret_enc"]), body),
            })
        status_code = r.status_code
        if 200 <= r.status_code < 300:
            await conn.execute(
                """UPDATE webhook_deliveries SET status = 'succeeded', attempts = $2, last_status_code = $3,
                          delivered_at = now(), last_error = NULL WHERE id = $1""",
                d["id"], attempt, status_code,
            )
            await conn.execute("UPDATE webhook_endpoints SET failure_count = 0 WHERE id = $1", d["endpoint_id"])
            return
        error = f"HTTP {r.status_code}"
    except AppError as e:
        error = e.message
    except Exception as e:  # タイムアウト・接続拒否など
        error = f"{type(e).__name__}: {e}"

    final = attempt >= MAX_ATTEMPTS
    await conn.execute(
        "UPDATE webhook_deliveries SET attempts = $2, last_status_code = $3, last_error = $4, status = $5 WHERE id = $1",
        d["id"], attempt, status_code, (error or "")[:500], "failed" if final else "pending",
    )
    if not final:
        raise RuntimeError(error)  # ジョブを失敗させ、指数バックオフで再送させる
    # 最終失敗: 連続失敗回数を数え、多すぎたらエンドポイントを自動停止してオーナーに知らせる
    fails = await conn.fetchval("UPDATE webhook_endpoints SET failure_count = failure_count + 1 WHERE id = $1 RETURNING failure_count",
                                d["endpoint_id"])
    if fails >= DISABLE_AFTER_FAILURES:
        await conn.execute("UPDATE webhook_endpoints SET is_active = FALSE WHERE id = $1", d["endpoint_id"])
        owner = await conn.fetchval("SELECT owner_id FROM shops WHERE id = $1", d["shop_id"])
        await notify(conn, owner, "webhook.disabled", "Webhook を自動停止しました", d["url"], {"endpoint_id": d["endpoint_id"]})
