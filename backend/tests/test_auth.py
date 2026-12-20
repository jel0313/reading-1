"""認証のテスト。各テストが「何を保証しているか」を読むと仕様が分かる。"""
import pytest

from tests.conftest import PASSWORD, login, make_user, register

pytestmark = pytest.mark.asyncio(loop_scope="session")

CSRF = {"X-Requested-With": "XMLHttpRequest"}


async def test_register_success(client):
    r = await client.post(
        "/api/auth/register", json={"email": "a@example.com", "password": PASSWORD, "display_name": "A"}
    )
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "a@example.com"
    assert "password_hash" not in body  # 秘密情報がレスポンスに含まれない


async def test_register_duplicate_email_is_case_insensitive(client):
    await register(client, "dup@example.com")
    r = await client.post(
        "/api/auth/register", json={"email": "DUP@example.com", "password": PASSWORD, "display_name": "x"}
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "USER_EMAIL_ALREADY_EXISTS"


async def test_register_weak_password_returns_all_reasons(client):
    r = await client.post(
        "/api/auth/register", json={"email": "w@example.com", "password": "short", "display_name": "w"}
    )
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "PASSWORD_POLICY_VIOLATION"
    rules = {d["rule"] for d in err["details"]}
    assert {"min_length", "digit"} <= rules


async def test_login_sets_httponly_refresh_cookie(client):
    await register(client, "c@example.com")
    r = await client.post("/api/auth/login", data={"username": "c@example.com", "password": PASSWORD})
    assert r.status_code == 200
    assert r.json()["token_type"] == "bearer"
    set_cookie = r.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=strict" in set_cookie and "path=/api/auth" in set_cookie


async def test_login_wrong_password_and_unknown_email_look_the_same(client):
    await register(client, "d@example.com")
    r1 = await client.post("/api/auth/login", data={"username": "d@example.com", "password": "wrong-pass-1"})
    r2 = await client.post("/api/auth/login", data={"username": "nobody@example.com", "password": "wrong-pass-1"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["error"]["code"] == r2.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"


async def test_account_locks_after_repeated_failures(client):
    await register(client, "lock@example.com")
    for _ in range(5):
        await client.post("/api/auth/login", data={"username": "lock@example.com", "password": "wrong-pass-1"})
    # 正しいパスワードでもロック中は入れない
    r = await client.post("/api/auth/login", data={"username": "lock@example.com", "password": PASSWORD})
    assert r.status_code == 423
    assert r.json()["error"]["code"] == "AUTH_ACCOUNT_LOCKED"
    assert int(r.headers["retry-after"]) > 0


async def test_me_requires_token(client):
    r = await client.get("/api/auth/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "AUTH_NOT_AUTHENTICATED"
    assert r.headers["www-authenticate"] == "Bearer"


async def test_tampered_token_is_rejected(client):
    _, headers = await make_user(client, "t@example.com")
    token = headers["Authorization"][:-3] + "abc"
    r = await client.get("/api/auth/me", headers={"Authorization": token})
    assert r.json()["error"]["code"] == "AUTH_TOKEN_INVALID"


async def test_refresh_rotates_token_and_detects_reuse(client):
    await register(client, "r@example.com")
    await client.post("/api/auth/login", data={"username": "r@example.com", "password": PASSWORD})
    old_cookie = client.cookies.get("refresh_token")

    r = await client.post("/api/auth/refresh", headers=CSRF)
    assert r.status_code == 200
    new_cookie = client.cookies.get("refresh_token")
    assert new_cookie and new_cookie != old_cookie  # ローテーションされた

    # 盗まれた古いトークンを攻撃者が使ったケース
    client.cookies.clear()
    client.cookies.set("refresh_token", old_cookie, domain="testserver.local", path="/api/auth")
    r = await client.post("/api/auth/refresh", headers=CSRF)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "AUTH_REFRESH_TOKEN_REUSED"

    # 系列ごと失効したので、正規ユーザーの新しいトークンも使えなくなっている
    client.cookies.clear()
    client.cookies.set("refresh_token", new_cookie, domain="testserver.local", path="/api/auth")
    r = await client.post("/api/auth/refresh", headers=CSRF)
    assert r.status_code == 401


async def test_refresh_requires_csrf_header(client):
    await register(client, "csrf@example.com")
    await client.post("/api/auth/login", data={"username": "csrf@example.com", "password": PASSWORD})
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "CSRF_HEADER_MISSING"


async def test_logout_revokes_refresh_token(client):
    await register(client, "lo@example.com")
    await client.post("/api/auth/login", data={"username": "lo@example.com", "password": PASSWORD})
    cookie = client.cookies.get("refresh_token")
    assert (await client.post("/api/auth/logout", headers=CSRF)).status_code == 204
    client.cookies.set("refresh_token", cookie, domain="testserver.local", path="/api/auth")
    r = await client.post("/api/auth/refresh", headers=CSRF)
    assert r.status_code == 401


async def test_change_password(client):
    _, headers = await make_user(client, "pw@example.com")
    r = await client.put(
        "/api/auth/password",
        headers=headers,
        json={"current_password": "wrong", "new_password": "NewPassword456"},
    )
    assert r.json()["error"]["code"] == "AUTH_WRONG_CURRENT_PASSWORD"
    r = await client.put(
        "/api/auth/password",
        headers=headers,
        json={"current_password": PASSWORD, "new_password": "NewPassword456"},
    )
    assert r.status_code == 204
    await login(client, "pw@example.com", "NewPassword456")
