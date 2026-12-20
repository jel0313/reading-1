"""
テスト共通設定。本物の PostgreSQL（noc_test）を使い、テストごとに全テーブルを空にする。

テスト用の小さなネットワーク（topo フィクスチャ）:

    CR01 (core_router)                      ← 根（上流なし）
     ├── AGR01 (agg_router) ─┬── GNB0001 (gnb)
     │                       ├── GNB0002 (gnb) ─┐  GNB0002 は AGR01 と AGR02 の
     │                       └── CU01 (cu)      │  両方につながる（冗長構成）
     │                            └── DU0001 (du)
     │                                 └── RU0001 (ru)
     └── AGR02 (agg_router) ────────────────────┘

    矢印は a(下流) → z(上流)。AGR01 が落ちると GNB0001・CU01・DU0001・RU0001 は圏外、
    GNB0002 は AGR02 経由で生き残る。
"""
import os

os.environ.update({
    "ENV": "test",
    "DATABASE_URL": os.getenv("TEST_DATABASE_URL", "postgresql://app:app@localhost:5432/noc_test"),
    "JWT_SECRET": "test-secret-test-secret-test-secret-0123456789",
    "ALLOWED_HOSTS": "testserver",
    "DB_POOL_MIN_SIZE": "1",
})

from dataclasses import dataclass  # noqa: E402

import httpx  # noqa: E402
import pytest_asyncio  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.db.migrate import run_migrations  # noqa: E402
from app.db.pool import get_pool  # noqa: E402
from app.infra import rate_limit  # noqa: E402
from app.main import app  # noqa: E402

PASSWORD = "Password123"
TABLES = ("users, refresh_tokens, api_keys, audit_logs, areas, sites, nodes, interfaces, links, traffic_samples, "
          "node_kpi_samples, alarms, alarm_events, masks")


@pytest_asyncio.fixture(scope="session", loop_scope="session", autouse=True)
async def _app():
    import asyncpg

    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    await conn.close()
    await run_migrations()
    async with app.router.lifespan_context(app):
        yield


@pytest_asyncio.fixture(loop_scope="session", autouse=True)
async def _clean():
    await get_pool().execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
    await get_pool().execute("UPDATE threshold_rules SET warning = d.w, critical = d.c FROM (VALUES "
                             "('link_utilization_pct', 80, 95), ('link_error_rate_ppm', 100, 1000), ('node_cpu_pct', 85, 95), "
                             "('node_mem_pct', 85, 95), ('node_temperature_c', 65, 75), ('node_prb_util_pct', 80, 95)) "
                             "AS d(m, w, c) WHERE metric = d.m")
    rate_limit.reset()
    yield


@pytest_asyncio.fixture(loop_scope="session")
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        yield c


async def make_user(client, role: str, email: str | None = None) -> dict[str, str]:
    email = email or f"{role}@example.com"
    await get_pool().execute(
        "INSERT INTO users (email, password_hash, display_name, role) VALUES ($1, $2, $3, $4) ON CONFLICT (email) DO NOTHING",
        email, hash_password(PASSWORD), role.capitalize(), role)
    r = await client.post("/api/v1/auth/login", data={"username": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    rate_limit.reset()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def make_api_key(client, scopes: list[str]) -> dict[str, str]:
    admin = await make_user(client, "admin")
    r = await client.post("/api/v1/admin/api-keys", headers=admin, json={"name": "collector", "scopes": scopes})
    assert r.status_code == 201, r.text
    return {"X-API-Key": r.json()["key"]}


@dataclass
class Topo:
    eng: dict[str, str]
    area: int
    sites: dict[str, int]
    nodes: dict[str, int]
    ifs: dict[str, int]      # "HOST:ifname" -> interface id
    links: dict[str, int]    # "A>Z" -> link id


_ip = iter(range(1, 250))


async def add_node(client, h, site_id: int, hostname: str, node_type: str, ifs: list[str], technology: str = "5G") -> dict:
    r = await client.post("/api/v1/nodes", headers=h, json={
        "site_id": site_id, "hostname": hostname, "node_type": node_type, "technology": technology,
        "vendor": "VendorX", "model": "M1", "mgmt_ip": f"10.0.0.{next(_ip)}",
        "interfaces": [{"name": n, "speed_mbps": 10000} for n in ifs]})
    assert r.status_code == 201, r.text
    return r.json()


async def build_topo(client) -> Topo:
    global _ip
    _ip = iter(range(1, 250))
    eng = await make_user(client, "engineer")
    area = (await client.post("/api/v1/areas", headers=eng, json={"code": "KANTO", "name": "関東"})).json()["id"]
    sites = {}
    for code, typ in [("TKY-DC01", "core_dc"), ("TKY-CO01", "central_office"), ("TKY-BS0001", "base_station"),
                      ("TKY-BS0002", "base_station")]:
        r = await client.post("/api/v1/sites", headers=eng, json={"area_id": area, "code": code, "name": code,
                                                                   "site_type": typ, "prefecture": "東京都"})
        assert r.status_code == 201, r.text
        sites[code] = r.json()["id"]
    spec = [
        ("TKY-CR01", "core_router", "TKY-DC01", ["d1", "d2"]),
        ("TKY-AGR01", "agg_router", "TKY-CO01", ["up", "d1", "d2", "d3"]),
        ("TKY-AGR02", "agg_router", "TKY-CO01", ["up", "d1"]),
        ("TKY-CU01", "cu", "TKY-CO01", ["up", "d1"]),
        ("TKY-GNB0001", "gnb", "TKY-BS0001", ["up"]),
        ("TKY-GNB0002", "gnb", "TKY-BS0002", ["up1", "up2"]),
        ("TKY-DU0001", "du", "TKY-BS0001", ["up", "d1"]),
        ("TKY-RU0001", "ru", "TKY-BS0001", ["up"]),
    ]
    nodes, ifs = {}, {}
    for host, typ, site, iflist in spec:
        n = await add_node(client, eng, sites[site], host, typ, iflist)
        nodes[host.split("-")[1]] = n["id"]
        for i in n["interfaces"]:
            ifs[f"{host.split('-')[1]}:{i['name']}"] = i["id"]
    links = {}
    for a, z, typ in [("AGR01:up", "CR01:d1", "aggregation"), ("AGR02:up", "CR01:d2", "aggregation"),
                      ("GNB0001:up", "AGR01:d1", "backhaul"), ("GNB0002:up1", "AGR01:d2", "backhaul"),
                      ("GNB0002:up2", "AGR02:d1", "backhaul"), ("CU01:up", "AGR01:d3", "backhaul"),
                      ("DU0001:up", "CU01:d1", "midhaul"), ("RU0001:up", "DU0001:d1", "fronthaul")]:
        r = await client.post("/api/v1/links", headers=eng, json={"link_type": typ, "a_interface_id": ifs[a], "z_interface_id": ifs[z]})
        assert r.status_code == 201, r.text
        links[f"{a.split(':')[0]}>{z.split(':')[0]}"] = r.json()["id"]
    return Topo(eng, area, sites, nodes, ifs, links)


async def raise_alarm(client, h, **body) -> httpx.Response:
    return await client.post("/api/v1/alarms", headers=h, json=body)
