"""基盤機能: Webhook 送信(SSRF/署名/リトライ) / ジョブ / レート制限 / メンテナンスモード / WebSocket / セキュリティ / 運用。"""
import json

import httpx
import pytest
from httpx_ws import aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport

from app.core import security
from app.infra import jobs
from app.infra.db import get_pool
from app.main import app
from app.modules.webhooks import service as webhook_service
from tests.conftest import (
    PASSWORD,
    checkout,
    make_address,
    make_product,
    make_shop,
    make_user,
    process_all,
)

pytestmark = pytest.mark.asyncio(loop_scope="session")


@pytest.fixture
def fake_dns(monkeypatch):
    """DNS 解決を差し替え（テスト環境はネットに出ないため）。"""
    table = {"hooks.example.com": ["93.184.216.34"], "evil.example.com": ["169.254.169.254"], "localhost": ["127.0.0.1"]}

    async def resolve(host):
        if host not in table:
            raise OSError("not found")
        return table[host]

    monkeypatch.setattr(webhook_service, "_resolve", resolve)


async def _shop(client):
    _, owner = await make_user(client, "owner@example.com")
    return owner, await make_shop(client, owner)


async def test_webhook_url_ssrf_protection(client, fake_dns):
    owner, shop = await _shop(client)
    url = f"/api/v1/shops/{shop['id']}/webhooks"
    for target in ("http://localhost:6379/", "http://evil.example.com/latest/meta-data", "http://10.0.0.5/x",
                   "http://user:pass@hooks.example.com/"):
        r = await client.post(url, headers=owner, json={"url": target, "events": ["order.created"]})
        assert r.json()["error"]["code"] == "WEBHOOK_URL_NOT_ALLOWED", target
    r = await client.post(url, headers=owner, json={"url": "https://hooks.example.com/in", "events": ["order.unknown"]})
    assert r.status_code == 422


async def test_webhook_delivery_is_signed_and_retried(client, external, fake_dns):
    owner, shop = await _shop(client)
    r = await client.post(f"/api/v1/shops/{shop['id']}/webhooks", headers=owner,
                          json={"url": "https://hooks.example.com/in", "events": ["order.created"]})
    secret, ep_id = r.json()["secret"], r.json()["id"]
    p = await make_product(client, owner, shop["id"])
    _, buyer = await make_user(client, "buyer@example.com")
    addr = await make_address(client, buyer)
    await client.put(f"/api/v1/cart/items/{p['variants'][0]['id']}", headers=buyer, json={"quantity": 1})

    external.status = 500  # 受信側が落ちている
    await checkout(client, buyer, addr)
    await process_all()
    d = (await client.get(f"/api/v1/shops/{shop['id']}/webhooks/{ep_id}/deliveries", headers=owner)).json()[0]
    assert d["status"] == "pending" and d["attempts"] == 1 and d["last_status_code"] == 500
    job = await get_pool().fetchrow("SELECT status, run_at > now() AS delayed FROM jobs WHERE type = 'webhook.deliver'")
    assert job["status"] == "queued" and job["delayed"]  # 指数バックオフで未来に再スケジュール

    external.status = 200  # 復旧
    await get_pool().execute("UPDATE jobs SET run_at = now() WHERE type = 'webhook.deliver'")
    await process_all()
    d = (await client.get(f"/api/v1/shops/{shop['id']}/webhooks/{ep_id}/deliveries", headers=owner)).json()[0]
    assert d["status"] == "succeeded" and d["attempts"] == 2

    req = external.captured[-1]
    assert req.headers["x-webhook-event"] == "order.created"
    # 受信側の立場で署名を検証できる
    security.verify_signature(secret, req.content, req.headers["x-webhook-signature"])
    assert json.loads(req.content)["data"]["shop_id"] == shop["id"]


async def test_jobs_go_dead_after_max_attempts_and_admin_can_retry(client):
    @jobs.job_handler("test.always_fail")
    async def fail(conn, payload):
        raise ValueError("boom")

    async with get_pool().acquire() as conn:
        await jobs.enqueue(conn, "test.always_fail", {}, max_attempts=2)
    for _ in range(2):
        await get_pool().execute("UPDATE jobs SET run_at = now() WHERE status = 'queued'")
        await jobs.run_once(get_pool())
    job = await get_pool().fetchrow("SELECT id, status, attempts, last_error FROM jobs WHERE type = 'test.always_fail'")
    assert job["status"] == "dead" and job["attempts"] == 2 and "boom" in job["last_error"]

    _, admin = await make_user(client, "admin@example.com", role="admin")
    dead = (await client.get("/api/v1/admin/jobs", headers=admin)).json()
    assert dead[0]["id"] == job["id"]
    assert (await client.post(f"/api/v1/admin/jobs/{job['id']}/retry", headers=admin)).json()["status"] == "queued"


async def test_job_dedupe_key(client):
    async with get_pool().acquire() as conn:
        await jobs.enqueue(conn, "email.send", {"to": "a"}, dedupe_key="once")
        await jobs.enqueue(conn, "email.send", {"to": "a"}, dedupe_key="once")
    assert await get_pool().fetchval("SELECT COUNT(*) FROM jobs WHERE dedupe_key = 'once'") == 1


async def test_login_rate_limit_uses_redis(client):
    codes = [(await client.post("/api/v1/auth/login", data={"username": "x@example.com", "password": PASSWORD})).status_code
             for _ in range(12)]
    assert codes.index(429) == 10
    r = await client.post("/api/v1/auth/login", data={"username": "x@example.com", "password": PASSWORD})
    assert int(r.headers["retry-after"]) >= 1


async def test_maintenance_mode_blocks_writes(client):
    _, admin = await make_user(client, "admin@example.com", role="admin")
    _, user = await make_user(client, "u@example.com")
    await client.put("/api/v1/admin/feature-flags/maintenance_mode", headers=admin, json={"enabled": True})
    r = await client.post("/api/v1/users/me/addresses", headers=user, json={})
    assert r.status_code == 503 and r.json()["error"]["code"] == "MAINTENANCE_MODE"
    assert (await client.get("/api/v1/products")).status_code == 200  # 読み取りは可
    await client.put("/api/v1/admin/feature-flags/maintenance_mode", headers=admin, json={"enabled": False})


async def test_feature_flag_disables_reviews(client):
    _, admin = await make_user(client, "admin@example.com", role="admin")
    _, user = await make_user(client, "u@example.com")
    await client.put("/api/v1/admin/feature-flags/reviews", headers=admin, json={"enabled": False})
    r = await client.post("/api/v1/products/1/reviews", headers=user, json={"rating": 5})
    assert r.json()["error"]["code"] == "FEATURE_DISABLED"


async def test_websocket_realtime_notification(client):
    """チケットで WebSocket に接続 → 注文イベント → 出店者の画面にリアルタイムで通知が届く。"""
    owner, shop = await _shop(client)
    p = await make_product(client, owner, shop["id"])
    _, buyer = await make_user(client, "buyer@example.com")
    addr = await make_address(client, buyer)
    await client.put(f"/api/v1/cart/items/{p['variants'][0]['id']}", headers=buyer, json={"quantity": 1})

    ticket = (await client.post("/api/v1/notifications/ws-ticket", headers=owner)).json()["ticket"]
    async with ASGIWebSocketTransport(app=app) as transport:
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as wsc:
            async with aconnect_ws(f"/api/v1/notifications/ws?ticket={ticket}", wsc) as ws:
                assert json.loads(await ws.receive_text())["kind"] == "hello"
                await checkout(client, buyer, addr)
                await process_all()
                msg = json.loads(await ws.receive_text(timeout=5))
                assert msg["kind"] == "notification" and msg["type"] == "order.created"
            # チケットは使い捨て
            with pytest.raises(Exception):
                async with aconnect_ws(f"/api/v1/notifications/ws?ticket={ticket}", wsc) as ws2:
                    await ws2.receive_text(timeout=2)


async def test_security_headers_and_error_format(client):
    r = await client.get("/api/v1/nope", headers={"X-Request-ID": "req-123"})
    assert r.status_code == 404
    body = r.json()["error"]
    assert body["code"] == "ROUTE_NOT_FOUND" and body["request_id"] == "req-123"
    h = r.headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert "default-src 'none'" in h["content-security-policy"] and h["cache-control"] == "no-store"


async def test_mass_assignment_rejected(client):
    _, h = await make_user(client, "m@example.com")
    r = await client.patch("/api/v1/users/me", headers=h, json={"display_name": "x", "role": "admin"})
    assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == "role"


async def test_ops_endpoints(client):
    assert (await client.get("/health/ready")).json() == {"status": "ok", "db": "ok", "redis": "ok"}
    await client.get("/api/v1/products")
    m = (await client.get("/metrics")).text
    assert 'http_requests_total{method="GET",route="/api/v1/products",status="200"}' in m
    assert "http_request_duration_seconds_bucket" in m


async def test_admin_dashboard_has_zero_filled_days(client):
    _, admin = await make_user(client, "admin@example.com", role="admin")
    d = (await client.get("/api/v1/admin/dashboard", headers=admin, params={"days": 7})).json()
    assert len(d["daily"]) == 7 and all(x["gmv"] == 0 for x in d["daily"])
