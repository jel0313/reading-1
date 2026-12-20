"""認証 API（/api/v1/auth/...）。"""
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import OAuth2PasswordRequestForm

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.dependencies import Conn, CurrentUser, client_ip, limit_by_ip, require_csrf_header
from app.models.user import Session
from app.schemas.auth import MeOut, PasswordIn, TokenOut
from app.schemas.common import errors
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _cookie_kwargs() -> dict:
    # HttpOnly: JavaScript から読めない / SameSite=strict: 他サイトからのリクエストには付かない / Path: 認証 API にだけ送る
    return {"httponly": True, "secure": get_settings().cookie_secure, "samesite": "strict", "path": "/api/v1/auth"}


def _respond(response: Response, session: Session) -> TokenOut:
    """アクセストークンは本文（JSON）で、リフレッシュトークンは Cookie で返す。"""
    s = get_settings()
    response.set_cookie(s.refresh_cookie_name, session.refresh_token, max_age=s.refresh_token_expire_days * 86400, **_cookie_kwargs())
    return TokenOut(access_token=session.access_token, expires_in=session.expires_in)


@router.post("/login", response_model=TokenOut, dependencies=[Depends(limit_by_ip("login", 10, 60))],
             responses=errors(401, 403, 423, 429))
async def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, response: Response, conn: Conn):
    """フォーム形式（username=メール, password）。/docs の Authorize ボタンからも使える。"""
    session = await auth_service.login(conn, form.username, form.password, request.headers.get("user-agent"), client_ip(request))
    return _respond(response, session)


@router.post("/refresh", response_model=TokenOut, dependencies=[Depends(require_csrf_header)], responses=errors(401))
async def refresh(request: Request, response: Response, conn: Conn):
    """Cookie のリフレッシュトークンを、新しいアクセストークン＋リフレッシュトークンに交換する。"""
    s = get_settings()
    raw = request.cookies.get(s.refresh_cookie_name)
    if not raw:
        raise AppError(ErrorCode.AUTH_REFRESH_TOKEN_MISSING)
    try:
        session = await auth_service.refresh(conn, raw, request.headers.get("user-agent"), client_ip(request))
    except AppError as e:
        # 失敗したら Cookie も消す（使えないトークンを持たせ続けない）
        e.headers = {**(e.headers or {}), "Set-Cookie": f"{s.refresh_cookie_name}=; Max-Age=0; Path=/api/v1/auth; HttpOnly; SameSite=strict"}
        raise
    return _respond(response, session)


@router.post("/logout", status_code=204, dependencies=[Depends(require_csrf_header)])
async def logout(request: Request, response: Response, conn: Conn):
    """このログインの系列を無効化し、Cookie を消す。"""
    await auth_service.logout(conn, request.cookies.get(get_settings().refresh_cookie_name))
    response.delete_cookie(get_settings().refresh_cookie_name, **_cookie_kwargs())


@router.get("/me", response_model=MeOut, responses=errors(401))
async def me(user: CurrentUser, conn: Conn):
    """ログイン中の利用者と、その人が持つ権限の一覧。"""
    u, permissions = await auth_service.me(conn, user)
    return MeOut(**vars(u), permissions=permissions)


@router.put("/password", status_code=204, responses=errors(400, 422))
async def change_password(data: PasswordIn, user: CurrentUser, response: Response, conn: Conn):
    """パスワード変更。他の端末のログインもすべて無効になる。"""
    await auth_service.change_password(conn, user, data.current_password, data.new_password)
    response.delete_cookie(get_settings().refresh_cookie_name, **_cookie_kwargs())
