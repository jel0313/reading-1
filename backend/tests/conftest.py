"""
テスト共通設定。

- 本物の PostgreSQL（shop_test）と Redis（DB 15）を使う。生 SQL・ロック・トランザクションは実物でしか検証できない。
- テストごとに全テーブルを TRUNCATE、Redis を FLUSHDB してテスト同士を独立させる。
- 外部 HTTP（Webhook 送信・決済サービスの通知）は RoutingTransport で横取りする:
    testserver 宛て → アプリ自身（ASGI）へ / それ以外 → テスト内の偽サーバー（captured に記録）
"""
import os

os.environ.update({
    "ENV": "test",
    "DATABASE_URL": os.getenv("TEST_DATABASE_URL", "postgresql://app:app@localhost:5432/shop_test"),
    "REDIS_URL": os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15"),
    "JWT_SECRET": "test-secret-test-secret-test-secret-0123456789",
    "ENCRYPTION_KEY": "ab" * 32,
    "MAIL_BACKEND": "memory",
    "STORAGE_LOCAL_DIR": "/tmp/marketplace-test-uploads",
    "API_BASE_URL": "http://testserver",
    "PUBLIC_BASE_URL": "http://localhost:3000",
    "ALLOWED_HOSTS": "testserver",
    "WEBHOOK_ALLOW_PRIVATE_TARGETS": "false",
    "DB_POOL_MIN_SIZE": "1",
})

import re  # noqa: E402
import uuid  # noqa: E402
from dataclasses import dataclass, field  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from app.infra import jobs, outbox  # noqa: E402
from app.infra.db import get_pool  # noqa: E402
from app.infra.http import set_http_client_factory  # noqa: E402
from app.infra.mailer import get_mailer  # noqa: E402
from app.infra.migrate import run_migrations  # noqa: E402
from app.infra.redis import get_redis  # noqa: E402
from app.main import app  # noqa: E402

PASSWORD = "Password123"
TABLES = ("users, user_identities, recovery_codes, refresh_tokens, one_time_tokens, addresses, shops, shop_members, api_keys, "
          "categories, products, product_variants, product_images, inventory, stock_movements, cart_items, coupons, checkouts, "
          "orders, order_items, order_status_history, coupon_redemptions, shipments, payment_intents, payment_events, refunds, "
          "reviews, outbox_events, jobs, idempotency_keys, notifications, webhook_endpoints, webhook_deliveries, audit_logs")


@dataclass
class ExternalHttp:
    """テスト内の「外部サーバー」。受け取ったリクエストを記録し、status を返す。"""
    captured: list[httpx.Request] = field(default_factory=list)
    status: int = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.captured.append(request)
        return httpx.Response(self.status, json={"ok": True})


class RoutingTransport(httpx.AsyncBaseTransport):
    def __init__(self, external: ExternalHttp) -> None:
        self.asgi = httpx.ASGITransport(app=app)
        self.mock = httpx.MockTransport(external.handler)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "testserver":
            return await self.asgi.handle_async_request(request)
        return await self.mock.handle_async_request(request)


@pytest_asyncio.fixture(scope="session", loop_scope="session", autouse=True)
async def _app():
    import asyncpg

    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")  # 毎回まっさらな DB からマイグレーション
    await conn.close()
    await run_migrations()
    async with app.router.lifespan_context(app):
        yield


@pytest_asyncio.fixture(loop_scope="session")
async def external() -> ExternalHttp:
    return ExternalHttp()


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def _clean(external: ExternalHttp):
    await get_pool().execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
    await get_pool().execute("UPDATE feature_flags SET enabled = (key = 'reviews')")
    await get_pool().execute(
        "INSERT INTO categories (id, parent_id, name, slug) VALUES (1, NULL, 'ファッション', 'fashion'), (2, 1, 'トップス', 'tops'), "
        "(3, 2, 'Tシャツ', 'tshirts'), (4, NULL, '食品', 'food')")
    await get_pool().execute("SELECT setval('categories_id_seq', 10)")
    await get_redis().flushdb()
    get_mailer().outbox.clear()
    set_http_client_factory(lambda: httpx.AsyncClient(transport=RoutingTransport(external), base_url="http://testserver"))
    yield


@pytest_asyncio.fixture(loop_scope="session")
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        yield c


# ---------------------------------------------------------------- ヘルパー
async def _reset_rate_limits() -> None:
    keys = [k async for k in get_redis().scan_iter("rl:*")]
    if keys:
        await get_redis().delete(*keys)


async def process_all(rounds: int = 10) -> None:
    """ワーカーの代わりに「outbox リレー → ジョブ実行」を、何も残らなくなるまで繰り返す。"""
    pool = get_pool()
    for _ in range(rounds):
        n = await outbox.relay_once(pool) + await jobs.run_once(pool)
        if n == 0:
            return


def last_mail_token(to: str) -> str:
    mail = [m for m in get_mailer().outbox if m.to == to][-1]
    return re.search(r"token=([\w\-]+)", mail.body).group(1)


async def register(client, email: str, name: str = "user", verify: bool = True) -> dict:
    r = await client.post("/api/v1/auth/register", json={"email": email, "password": PASSWORD, "display_name": name})
    assert r.status_code == 201, r.text
    await _reset_rate_limits()  # ヘルパーで大量に作るときにレート制限に引っかからないように
    if verify:
        await get_pool().execute("UPDATE users SET email_verified_at = now() WHERE id = $1", r.json()["id"])
    return r.json()


async def login(client, email: str, password: str = PASSWORD) -> dict[str, str]:
    r = await client.post("/api/v1/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    await _reset_rate_limits()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def make_user(client, email: str, name: str = "user", role: str = "customer") -> tuple[dict, dict[str, str]]:
    u = await register(client, email, name)
    if role != "customer":
        await get_pool().execute("UPDATE users SET role = $2 WHERE id = $1", u["id"], role)
    return u, await login(client, email)


async def make_shop(client, headers, slug: str = "shop-a", approve: bool = True) -> dict:
    r = await client.post("/api/v1/shops", headers=headers, json={"slug": slug, "name": slug.upper()})
    assert r.status_code == 201, r.text
    if approve:
        await get_pool().execute("UPDATE shops SET status = 'active' WHERE id = $1", r.json()["id"])
    return r.json()


async def make_product(client, headers, shop_id: int, *, name: str = "Tシャツ", price: int = 1000, stock: int = 10,
                       category_id: int | None = 3, sku: str | None = None) -> dict:
    r = await client.post(f"/api/v1/shops/{shop_id}/products", headers=headers, json={
        "name": name, "category_id": category_id, "status": "published",
        "variants": [{"sku": sku or f"SKU-{uuid.uuid4().hex[:8]}", "name": "M", "price": price, "initial_stock": stock}]})
    assert r.status_code == 201, r.text
    return r.json()


async def make_address(client, headers) -> int:
    r = await client.post("/api/v1/users/me/addresses", headers=headers, json={
        "name": "山田太郎", "postal_code": "100-0001", "prefecture": "東京都", "city": "千代田区", "line1": "1-1", "phone": "03-1234-5678"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def checkout(client, headers, address_id: int, coupon_codes: list[str] | None = None, key: str | None = None):
    return await client.post("/api/v1/checkout", headers={**headers, "Idempotency-Key": key or str(uuid.uuid4())},
                             json={"address_id": address_id, "coupon_codes": coupon_codes or []})


async def pay(client, headers, checkout_id: str, result: str = "succeeded") -> None:
    r = await client.post(f"/api/v1/checkouts/{checkout_id}/pay", headers=headers)
    assert r.status_code == 200, r.text
    ref = r.json()["redirect_url"].rsplit("/", 1)[-1]
    r = await client.post(f"/api/v1/mockpay/{ref}/complete", json={"result": result})
    assert r.status_code == 200, r.text
    await process_all()  # Webhook 送信ジョブ → アプリの Webhook 受信 → outbox → 通知 …


@pytest.fixture
def anyio_backend():
    return "asyncio"
