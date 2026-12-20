"""認証のテスト: メール認証 / ログイン / ロック / リフレッシュ / 2FA / パスワードリセット / セッション / OAuth。"""
from urllib.parse import parse_qs, urlparse

import pyotp
import pytest

from tests.conftest import (
    PASSWORD,
    last_mail_token,
    login,
    make_user,
    process_all,
    register,
)

pytestmark = pytest.mark.asyncio(loop_scope="session")
CSRF = {"X-Requested-With": "XMLHttpRequest"}


async def test_register_sends_verification_email_via_job(client):
    u = await register(client, "new@example.com", verify=False)
    assert u["email_verified_at"] is None
    await process_all()  # メールはジョブで送られる
    token = last_mail_token("new@example.com")
    r = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert r.status_code == 200
    # 同じリンクは 2 回使えない
    r = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert r.json()["error"]["code"] == "AUTH_ONE_TIME_TOKEN_INVALID"
    h = await login(client, "new@example.com")
    assert (await client.get("/api/v1/auth/me", headers=h)).json()["email_verified_at"] is not None


async def test_duplicate_email_case_insensitive(client):
    await register(client, "dup@example.com")
    r = await client.post("/api/v1/auth/register", json={"email": "DUP@Example.com", "password": PASSWORD, "display_name": "x"})
    assert r.json()["error"]["code"] == "USER_EMAIL_ALREADY_EXISTS"


async def test_password_policy_returns_all_reasons(client):
    r = await client.post("/api/v1/auth/register", json={"email": "w@example.com", "password": "abc", "display_name": "w"})
    assert r.status_code == 422
    assert {"min_length", "digit"} <= {d["rule"] for d in r.json()["error"]["details"]}


async def test_unknown_email_and_wrong_password_look_identical(client):
    await register(client, "a@example.com")
    r1 = await client.post("/api/v1/auth/login", data={"username": "a@example.com", "password": "wrongpass1"})
    r2 = await client.post("/api/v1/auth/login", data={"username": "nobody@example.com", "password": "wrongpass1"})
    assert r1.json()["error"]["code"] == r2.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"


async def test_account_lock(client):
    await register(client, "lock@example.com")
    for _ in range(5):
        await client.post("/api/v1/auth/login", data={"username": "lock@example.com", "password": "wrongpass1"})
    r = await client.post("/api/v1/auth/login", data={"username": "lock@example.com", "password": PASSWORD})
    assert r.status_code == 423 and int(r.headers["retry-after"]) > 0


async def test_refresh_rotation_and_reuse_detection(client):
    await register(client, "r@example.com")
    await client.post("/api/v1/auth/login", data={"username": "r@example.com", "password": PASSWORD})
    old = client.cookies.get("refresh_token")
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 200
    new = client.cookies.get("refresh_token")
    assert new != old
    client.cookies.clear()
    client.cookies.set("refresh_token", old, domain="testserver.local", path="/api/v1/auth")
    r = await client.post("/api/v1/auth/refresh", headers=CSRF)
    assert r.json()["error"]["code"] == "AUTH_REFRESH_TOKEN_REUSED"
    client.cookies.clear()
    client.cookies.set("refresh_token", new, domain="testserver.local", path="/api/v1/auth")
    assert (await client.post("/api/v1/auth/refresh", headers=CSRF)).status_code == 401  # 系列ごと失効


async def test_refresh_requires_csrf_header(client):
    await register(client, "c@example.com")
    await client.post("/api/v1/auth/login", data={"username": "c@example.com", "password": PASSWORD})
    assert (await client.post("/api/v1/auth/refresh")).json()["error"]["code"] == "CSRF_HEADER_MISSING"


async def test_mfa_full_flow(client):
    _, h = await make_user(client, "mfa@example.com")
    setup = (await client.post("/api/v1/auth/mfa/setup", headers=h)).json()
    totp = pyotp.TOTP(setup["secret"])
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    r = await client.post("/api/v1/auth/mfa/enable", headers=h, json={"code": "000000"})
    assert r.json()["error"]["code"] == "AUTH_MFA_INVALID_CODE"
    codes = (await client.post("/api/v1/auth/mfa/enable", headers=h, json={"code": totp.now()})).json()["recovery_codes"]
    assert len(codes) == 10

    # パスワードだけではログインできず、mfa_token が返る
    r = await client.post("/api/v1/auth/login", data={"username": "mfa@example.com", "password": PASSWORD})
    body = r.json()
    assert body["mfa_required"] is True and body["access_token"] is None

    code = totp.now()
    r = await client.post("/api/v1/auth/login/mfa", json={"mfa_token": body["mfa_token"], "code": code})
    assert r.status_code == 200 and r.json()["access_token"]
    # 同じコードの使い回し（リプレイ）は拒否
    r = await client.post("/api/v1/auth/login/mfa", json={"mfa_token": body["mfa_token"], "code": code})
    assert r.json()["error"]["code"] == "AUTH_MFA_INVALID_CODE"
    # リカバリーコードは 1 回だけ使える
    r = await client.post("/api/v1/auth/login/mfa", json={"mfa_token": body["mfa_token"], "code": codes[0]})
    assert r.status_code == 200
    r = await client.post("/api/v1/auth/login/mfa", json={"mfa_token": body["mfa_token"], "code": codes[0]})
    assert r.status_code == 401


async def test_password_reset_revokes_sessions(client):
    _, h = await make_user(client, "pw@example.com")
    r = await client.post("/api/v1/auth/forgot-password", json={"email": "pw@example.com"})
    assert r.status_code == 202
    # 存在しないメールでも同じ応答（登録有無を漏らさない）
    r2 = await client.post("/api/v1/auth/forgot-password", json={"email": "ghost@example.com"})
    assert r2.status_code == 202 and r2.json() == r.json()
    await process_all()
    token = last_mail_token("pw@example.com")
    r = await client.post("/api/v1/auth/reset-password", json={"token": token, "new_password": "BrandNew4567"})
    assert r.status_code == 200
    assert (await client.get("/api/v1/auth/sessions", headers=h)).json() == []
    await login(client, "pw@example.com", "BrandNew4567")


async def test_sessions_list_and_revoke(client):
    await register(client, "s@example.com")
    h1 = await login(client, "s@example.com")
    await login(client, "s@example.com")
    sessions = (await client.get("/api/v1/auth/sessions", headers=h1)).json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    other = next(s for s in sessions if not s["current"])
    assert (await client.delete(f"/api/v1/auth/sessions/{other['id']}", headers=h1)).status_code == 204
    assert len((await client.get("/api/v1/auth/sessions", headers=h1)).json()) == 1


async def test_oauth_mock_flow_with_pkce_and_state(client):
    r = await client.get("/api/v1/auth/oauth/mock/start", params={"redirect_uri": "http://localhost:3000/oauth/callback"})
    authorize_url = r.json()["authorize_url"]
    # IdP の認可画面（モックなので即リダイレクト）
    path = urlparse(authorize_url)
    r = await client.get(f"{path.path}?{path.query}&email=oauth@example.com&name=OAuthTaro")
    assert r.status_code == 302
    q = parse_qs(urlparse(r.headers["location"]).query)
    r = await client.post("/api/v1/auth/oauth/mock/callback", json={"code": q["code"][0], "state": q["state"][0]})
    assert r.status_code == 200, r.text
    me = (await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})).json()
    assert me["email"] == "oauth@example.com" and me["email_verified_at"] is not None
    # state は使い捨て（同じ state での再送は拒否）
    r = await client.post("/api/v1/auth/oauth/mock/callback", json={"code": q["code"][0], "state": q["state"][0]})
    assert r.json()["error"]["code"] == "AUTH_OAUTH_STATE_INVALID"


async def test_oauth_rejects_foreign_redirect_uri(client):
    r = await client.get("/api/v1/auth/oauth/mock/start", params={"redirect_uri": "https://evil.example.com/cb"})
    assert r.status_code == 422


async def test_suspended_user_is_locked_out_immediately(client):
    u, h = await make_user(client, "bad@example.com")
    _, admin = await make_user(client, "admin@example.com", role="admin")
    r = await client.patch(f"/api/v1/admin/users/{u['id']}", headers=admin, json={"status": "suspended"})
    assert r.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=h)).json()["error"]["code"] == "AUTH_ACCOUNT_SUSPENDED"
