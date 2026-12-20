"""
FastAPI の依存関数（Dependency Injection）。

【学習ポイント】
- Depends(関数) と書くと、FastAPI がリクエストごとにその関数を呼んで結果を引数に入れてくれる。
- 「認証済みユーザーを取り出す」「管理者か確認する」「DB 接続を借りる」などの共通処理を
  ルーターごとに書かずに済む。依存関数の中で例外を投げれば、そこで処理が止まる。
- 依存関数は他の依存関数に依存できる（require_admin → get_actor → get_conn）。
"""
from collections.abc import Callable
from typing import Annotated

import asyncpg
from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer

from app.core import security
from app.core.actor import Actor
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.rate_limit import limiter
from app.db.pool import get_conn
from app.repositories import user_repo

# tokenUrl は /docs の「Authorize」ボタンがログインに使う URL。
# auto_error=False にして、トークンが無い場合のエラーを自前の形式で返す。
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)

Conn = Annotated[asyncpg.Connection, Depends(get_conn)]


def client_ip(request: Request) -> str | None:
    # 注意: リバースプロキシの裏では request.client.host はプロキシの IP になる。
    # その場合は uvicorn の --proxy-headers / --forwarded-allow-ips で
    # 信頼できるプロキシの X-Forwarded-For だけを採用するよう設定する。
    return request.client.host if request.client else None


async def get_actor(
    request: Request, conn: Conn, token: Annotated[str | None, Depends(oauth2_scheme)]
) -> Actor:
    if not token:
        raise AppError(ErrorCode.AUTH_NOT_AUTHENTICATED, headers={"WWW-Authenticate": "Bearer"})
    payload = security.decode_access_token(token)

    # JWT の中身だけを信じず、DB で最新状態（無効化・ロール変更）を確認する。
    # → 毎回 1 クエリかかるが、無効化したユーザーを即座に締め出せる。
    #   （性能優先なら JWT の role をそのまま信じ、寿命を短くする設計もある。トレードオフ）
    user = await user_repo.get_by_id(conn, int(payload["sub"]))
    if user is None:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID, headers={"WWW-Authenticate": "Bearer"})
    if not user["is_active"]:
        raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)
    return Actor(
        id=user["id"],
        email=user["email"],
        display_name=user["display_name"],
        role=user["role"],
        ip=client_ip(request),
    )


CurrentActor = Annotated[Actor, Depends(get_actor)]


async def require_admin(actor: CurrentActor) -> Actor:
    if not actor.is_admin:
        raise AppError(ErrorCode.ADMIN_REQUIRED)
    return actor


AdminActor = Annotated[Actor, Depends(require_admin)]


def rate_limit(name: str, limit: int, window_seconds: int) -> Callable:
    """
    依存関数を「作る」関数（ファクトリ）。
    使い方: @router.post("/login", dependencies=[Depends(rate_limit("login", 10, 60))])
    """

    async def _dep(request: Request) -> None:
        if get_settings().rate_limit_enabled:
            limiter.hit(f"{name}:{client_ip(request)}", limit, window_seconds)

    return _dep


async def require_csrf_header(request: Request) -> None:
    """
    CSRF（クロスサイトリクエストフォージェリ）対策。
    リフレッシュトークンは Cookie で自動送信されるので、罠サイトから
    <form action="https://api/.../refresh" method="post"> を送らせる攻撃が理論上可能。
    「独自ヘッダー付き」を必須にすると、ブラウザは別オリジンからの独自ヘッダー付きリクエストに
    CORS プリフライトを要求するため、許可していないオリジンからは送れなくなる。
    （SameSite=Strict の Cookie と合わせて二重の防御）
    """
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        raise AppError(ErrorCode.CSRF_HEADER_MISSING)
