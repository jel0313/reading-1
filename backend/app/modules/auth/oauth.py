"""
OAuth 2.0 / OpenID Connect ログイン（「Google でログイン」の仕組み）。

【Authorization Code Flow + PKCE】
  ① フロント → API: /oauth/mock/start           … state と code_verifier を作り Redis に保存
  ② API → フロント: authorize_url                … code_challenge = SHA256(code_verifier) を付ける
  ③ ブラウザ → IdP: ログイン・同意
  ④ IdP → ブラウザ: redirect_uri?code=xxx&state=yyy
  ⑤ フロント → API: /oauth/mock/callback {code, state}
  ⑥ API → IdP: code + code_verifier でトークン交換 → ユーザー情報を取得

【セキュリティ上の要点】
- state   : ④で返ってきた state が①で作ったものと一致するか確認 → CSRF（ログインさせ攻撃）対策
- PKCE    : 途中で code を盗まれても、code_verifier を知らないとトークンに交換できない
- redirect_uri は許可リストで検証 → オープンリダイレクト対策

開発用に「MockProvider」を内蔵（本物の Google の設定なしで流れを体験できる）。
GoogleProvider は実際のエンドポイントを使う実装例。
"""
import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlencode

from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra.http import http_client
from app.infra.redis import get_redis


@dataclass
class UserInfo:
    subject: str
    email: str
    email_verified: bool
    name: str


class OAuthProvider(Protocol):
    name: str

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str: ...
    async def exchange(self, code: str, code_verifier: str, redirect_uri: str) -> UserInfo: ...


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")


class MockProvider:
    """開発用 IdP。/api/v1/oauth-mock/authorize がログイン画面の代わりになる。"""

    name = "mock"

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        q = urlencode({"state": state, "code_challenge": code_challenge, "redirect_uri": redirect_uri,
                       "code_challenge_method": "S256"})
        return f"{get_settings().api_base_url}/api/v1/oauth-mock/authorize?{q}"

    async def exchange(self, code: str, code_verifier: str, redirect_uri: str) -> UserInfo:
        raw = await get_redis().getdel(f"oauth-mock:code:{code}")  # 認可コードは 1 回限り
        if not raw:
            raise AppError(ErrorCode.AUTH_OAUTH_FAILED)
        data = json.loads(raw)
        if data["redirect_uri"] != redirect_uri or data["code_challenge"] != pkce_challenge(code_verifier):
            raise AppError(ErrorCode.AUTH_OAUTH_FAILED, "PKCE の検証に失敗しました。")
        return UserInfo(subject=f"mock-{data['email']}", email=data["email"], email_verified=True, name=data["name"])


class GoogleProvider:
    """本番用の実装例（GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET が必要）。"""

    name = "google"

    def __init__(self, client_id: str, client_secret: str) -> None:
        self.client_id, self.client_secret = client_id, client_secret

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        q = urlencode({"client_id": self.client_id, "response_type": "code", "scope": "openid email profile",
                       "redirect_uri": redirect_uri, "state": state, "code_challenge": code_challenge,
                       "code_challenge_method": "S256"})
        return f"https://accounts.google.com/o/oauth2/v2/auth?{q}"

    async def exchange(self, code: str, code_verifier: str, redirect_uri: str) -> UserInfo:
        async with http_client() as client:
            r = await client.post("https://oauth2.googleapis.com/token", data={
                "code": code, "client_id": self.client_id, "client_secret": self.client_secret,
                "redirect_uri": redirect_uri, "grant_type": "authorization_code", "code_verifier": code_verifier})
            if r.status_code != 200:
                raise AppError(ErrorCode.AUTH_OAUTH_FAILED)
            token = r.json()["access_token"]
            u = await client.get("https://openidconnect.googleapis.com/v1/userinfo",
                                 headers={"Authorization": f"Bearer {token}"})
            if u.status_code != 200:
                raise AppError(ErrorCode.AUTH_OAUTH_FAILED)
            d = u.json()
        return UserInfo(subject=d["sub"], email=d["email"], email_verified=d.get("email_verified", False), name=d.get("name", ""))


def get_provider(name: str) -> OAuthProvider:
    if name == "mock" and get_settings().oauth_mock_enabled:
        return MockProvider()
    raise AppError(ErrorCode.ROUTE_NOT_FOUND, "このログイン方法には対応していません。")


def validate_redirect_uri(redirect_uri: str) -> None:
    # 自サイト配下の URL だけ許可（任意 URL を許すと、認可コードを攻撃者のサイトへ飛ばされる）
    base = get_settings().public_base_url.rstrip("/")
    if not (redirect_uri == base or redirect_uri.startswith(base + "/")):
        raise AppError(ErrorCode.VALIDATION_ERROR, "redirect_uri が許可されていません。")


async def start(provider_name: str, redirect_uri: str) -> str:
    provider = get_provider(provider_name)
    validate_redirect_uri(redirect_uri)
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    await get_redis().set(f"oauth:state:{state}",
                          json.dumps({"provider": provider_name, "verifier": verifier, "redirect_uri": redirect_uri}), ex=600)
    return provider.authorize_url(state, pkce_challenge(verifier), redirect_uri)


async def callback(provider_name: str, code: str, state: str) -> UserInfo:
    raw = await get_redis().getdel(f"oauth:state:{state}")  # state も 1 回限り
    if not raw:
        raise AppError(ErrorCode.AUTH_OAUTH_STATE_INVALID)
    saved = json.loads(raw)
    if saved["provider"] != provider_name:
        raise AppError(ErrorCode.AUTH_OAUTH_STATE_INVALID)
    return await get_provider(provider_name).exchange(code, saved["verifier"], saved["redirect_uri"])


# ---------------------------------------------------------------- 開発用の偽 IdP
mock_idp_router = APIRouter(prefix="/oauth-mock", tags=["oauth-mock (dev only)"])


@mock_idp_router.get("/authorize", include_in_schema=False)
async def mock_authorize(
    state: str, code_challenge: str, redirect_uri: str,
    email: str = Query("oauth-user@example.com"), name: str = Query("OAuth User"),
):
    """本物の IdP ならここでログイン画面が出る。モックなので即座に code を発行してリダイレクトする。"""
    if not get_settings().oauth_mock_enabled:
        raise AppError(ErrorCode.ROUTE_NOT_FOUND)
    validate_redirect_uri(redirect_uri)
    code = secrets.token_urlsafe(24)
    await get_redis().set(f"oauth-mock:code:{code}", json.dumps(
        {"email": email, "name": name, "code_challenge": code_challenge, "redirect_uri": redirect_uri}), ex=120)
    return RedirectResponse(f"{redirect_uri}?{urlencode({'code': code, 'state': state})}", status_code=302)
