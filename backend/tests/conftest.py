"""
テストの共通設定（pytest のフィクスチャ）。

【方針】
- 本物の PostgreSQL（テスト用 DB）を使う。生 SQL を書いているので、モックではなく実 DB で
  SQL ごと検証しないと意味がない。
- テストごとに全テーブルを TRUNCATE して、テスト同士が影響し合わないようにする。
- httpx.AsyncClient + ASGITransport で、サーバーを起動せずにアプリを直接呼び出す。
"""
import os

# app を import する前に環境変数を設定する（設定は最初の読み込み時にキャッシュされるため）
os.environ.setdefault("ENV", "test")
os.environ.setdefault("DATABASE_URL", "postgresql://app:app@localhost:5432/taskboard_test")
os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret-0123456789")
os.environ.setdefault("MAX_BODY_BYTES", "20000")
os.environ.setdefault("ALLOWED_HOSTS", "testserver")
os.environ.setdefault("RATE_LIMIT_ENABLED", "true")

import httpx
import pytest
import pytest_asyncio

from app.core.rate_limit import limiter
from app.db.migrate import run_migrations
from app.db.pool import get_pool
from app.main import app

PASSWORD = "Password123"


@pytest_asyncio.fixture(scope="session", loop_scope="session", autouse=True)
async def _app_lifespan():
    await run_migrations()
    # lifespan（DB プール作成）を手動で動かす
    async with app.router.lifespan_context(app):
        yield


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def _clean_db():
    async with get_pool().acquire() as conn:
        await conn.execute(
            "TRUNCATE users, refresh_tokens, projects, project_members, tasks, comments, audit_logs "
            "RESTART IDENTITY CASCADE"
        )
    limiter.reset()
    yield


@pytest_asyncio.fixture(loop_scope="session")
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


async def register(client: httpx.AsyncClient, email: str, name: str = "user") -> dict:
    r = await client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "display_name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def login(client: httpx.AsyncClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    r = await client.post("/api/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def make_user(client: httpx.AsyncClient, email: str, name: str = "user") -> tuple[dict, dict[str, str]]:
    user = await register(client, email, name)
    return user, await login(client, email)


async def make_admin(client: httpx.AsyncClient, email: str = "admin@example.com") -> dict[str, str]:
    user = await register(client, email, "admin")
    async with get_pool().acquire() as conn:
        await conn.execute("UPDATE users SET role = 'admin' WHERE id = $1", user["id"])
    return await login(client, email)
