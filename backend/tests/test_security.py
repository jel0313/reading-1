"""セキュリティ・共通エラー形式のテスト。"""
import pytest

from tests.conftest import PASSWORD, make_admin, make_user

pytestmark = pytest.mark.asyncio(loop_scope="session")


async def test_security_headers_are_set(client):
    r = await client.get("/health/live")
    h = r.headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert "default-src 'none'" in h["content-security-policy"]
    assert h["referrer-policy"] == "no-referrer"
    assert "x-request-id" in h


async def test_api_responses_are_not_cached(client):
    r = await client.get("/api/auth/me")
    assert r.headers["cache-control"] == "no-store"


async def test_request_id_is_propagated_into_error_body(client):
    r = await client.get("/api/auth/me", headers={"X-Request-ID": "my-req-123"})
    assert r.headers["x-request-id"] == "my-req-123"
    assert r.json()["error"]["request_id"] == "my-req-123"


async def test_malicious_request_id_is_replaced(client):
    r = await client.get("/health/live", headers={"X-Request-ID": "bad\nvalue<script>"})
    assert r.headers["x-request-id"] != "bad\nvalue<script>"


async def test_unknown_route_uses_common_error_format(client):
    r = await client.get("/api/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "ROUTE_NOT_FOUND"


async def test_method_not_allowed(client):
    r = await client.delete("/api/auth/me")
    assert r.json()["error"]["code"] == "METHOD_NOT_ALLOWED"


async def test_validation_error_format(client):
    _, headers = await make_user(client, "v@example.com")
    r = await client.post("/api/projects", headers=headers, json={"name": ""})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert err["details"][0]["field"] == "name"
    assert err["details"][0]["location"] == "body"


async def test_unknown_fields_are_rejected_mass_assignment(client):
    _, headers = await make_user(client, "m@example.com")
    # 一般ユーザーが自分を admin にしようとする
    r = await client.patch("/api/users/me", headers=headers, json={"display_name": "x", "role": "admin"})
    assert r.status_code == 422
    assert r.json()["error"]["details"][0]["field"] == "role"


async def test_body_too_large(client):
    _, headers = await make_user(client, "big@example.com")
    r = await client.post("/api/projects", headers=headers, json={"name": "a", "description": "x" * 50_000})
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "REQUEST_TOO_LARGE"


async def test_login_rate_limit(client):
    codes = []
    for _ in range(12):
        r = await client.post("/api/auth/login", data={"username": "x@example.com", "password": PASSWORD})
        codes.append(r.status_code)
    assert 429 in codes
    assert codes.index(429) == 10  # 11 回目で制限


async def test_sql_injection_in_search_is_harmless(client):
    admin = await make_admin(client)
    r = await client.get("/api/users", headers=admin, params={"q": "' OR 1=1; DROP TABLE users; --"})
    assert r.status_code == 200
    assert r.json()["total"] == 0  # 文字列として検索されただけ
    assert (await client.get("/api/users", headers=admin)).json()["total"] == 1  # テーブルは無事


async def test_invalid_sort_value_is_rejected(client):
    _, headers = await make_user(client, "s@example.com")
    p = (await client.post("/api/projects", headers=headers, json={"name": "p"})).json()
    r = await client.get(f"/api/projects/{p['id']}/tasks", headers=headers, params={"sort": "id; DROP TABLE tasks"})
    assert r.status_code == 422
