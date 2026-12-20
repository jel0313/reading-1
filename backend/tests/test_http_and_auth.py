"""HTTP の基本（ヘッダー・エラー形式）と、認証・認可のテスト。"""
import pytest

from tests.conftest import PASSWORD, make_api_key, make_user

pytestmark = pytest.mark.asyncio(loop_scope="session")
CSRF = {"X-Requested-With": "XMLHttpRequest"}


async def test_error_format_and_request_id(client):
    r = await client.get("/api/v1/nope", headers={"X-Request-ID": "req-1"})
    assert r.status_code == 404
    assert r.json() == {"error": {"code": "ROUTE_NOT_FOUND", "message": "指定された URL は存在しません。", "request_id": "req-1"}}
    assert r.headers["x-request-id"] == "req-1"


async def test_security_headers(client):
    h = (await client.get("/health/live")).headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert "default-src 'none'" in h["content-security-policy"]


async def test_method_not_allowed(client):
    assert (await client.put("/api/v1/auth/me")).json()["error"]["code"] == "METHOD_NOT_ALLOWED"


async def test_cors_preflight(client):
    r = await client.options("/api/v1/nodes", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "PATCH",
                                                       "Access-Control-Request-Headers": "If-Match"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "http://localhost:3000"
    r = await client.options("/api/v1/nodes", headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in r.headers


async def test_unauthenticated(client):
    r = await client.get("/api/v1/nodes")
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"


async def test_login_me_and_permissions(client):
    h = await make_user(client, "operator")
    me = (await client.get("/api/v1/auth/me", headers=h)).json()
    assert me["role"] == "operator" and "mask:write" in me["permissions"] and "facility:write" not in me["permissions"]


async def test_rbac_denies_with_reason(client):
    viewer = await make_user(client, "viewer")
    r = await client.post("/api/v1/areas", headers=viewer, json={"code": "KANTO", "name": "関東"})
    assert r.status_code == 403
    assert r.json()["error"]["details"] == [{"required_permission": "facility:write", "your_role": "viewer"}]


async def test_wrong_password_and_lockout(client):
    await make_user(client, "viewer", "v@example.com")
    for _ in range(5):
        r = await client.post("/api/v1/auth/login", data={"username": "v@example.com", "password": "wrongpass1"})
        assert r.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"
    r = await client.post("/api/v1/auth/login", data={"username": "v@example.com", "password": PASSWORD})
    assert r.status_code == 423 and int(r.headers["retry-after"]) > 0


async def test_refresh_rotation_and_reuse(client):
    await make_user(client, "viewer", "r@example.com")
    await client.post("/api/v1/auth/login", data={"username": "r@example.com", "password": PASSWORD})
    old = client.cookies.get("refresh_token")
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 200
    assert (await client.post("/api/v1/auth/refresh")).json()["error"]["code"] == "CSRF_HEADER_MISSING"
    client.cookies.clear()
    client.cookies.set("refresh_token", old, domain="testserver.local", path="/api/v1/auth")
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).json()["error"]["code"] == "AUTH_REFRESH_TOKEN_REUSED"


async def test_disabled_user_rejected_immediately(client):
    admin = await make_user(client, "admin")
    h = await make_user(client, "operator")
    uid = (await client.get("/api/v1/auth/me", headers=h)).json()["id"]
    await client.patch(f"/api/v1/admin/users/{uid}", headers=admin, json={"is_active": False})
    assert (await client.get("/api/v1/nodes", headers=h)).json()["error"]["code"] == "AUTH_ACCOUNT_DISABLED"


async def test_api_key_scopes(client):
    admin = await make_user(client, "admin")
    r = await client.post("/api/v1/admin/api-keys", headers=admin, json={"name": "x", "scopes": ["facility:write"]})
    assert r.status_code == 422  # 人の操作（設備変更）は API キーに付与できない
    key = await make_api_key(client, ["telemetry:ingest"])
    assert (await client.get("/api/v1/nodes", headers=key)).json()["error"]["details"][0]["required_permission"] == "read"
    assert (await client.get("/api/v1/auth/me", headers=key)).status_code == 403  # 人専用
    assert (await client.get("/api/v1/nodes", headers={"X-API-Key": "nk_bad_key"})).json()["error"]["code"] == "AUTH_API_KEY_INVALID"


async def test_mass_assignment_rejected(client):
    eng = await make_user(client, "engineer")
    r = await client.post("/api/v1/areas", headers=eng, json={"code": "KANTO", "name": "関東", "id": 999})
    assert r.status_code == 422 and r.json()["error"]["details"][0]["field"] == "id"


async def test_ops_endpoints(client):
    assert (await client.get("/health/ready")).json() == {"status": "ok", "db": "ok"}
    assert "http_requests_total" in (await client.get("/metrics")).text


async def test_production_refuses_unsafe_settings():
    """本番で開発用の秘密鍵・HTTP 用 Cookie 設定のまま起動しようとすると、起動時にエラーになる。"""
    from pydantic import ValidationError

    from app.core.config import Settings
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(env="production", jwt_secret="dev-only-jwt-secret-change-me-0123456789abcdef", cookie_secure=True)
    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(env="production", jwt_secret="x" * 64, cookie_secure=False)
    assert Settings(env="production", jwt_secret="x" * 64, cookie_secure=True).is_production
