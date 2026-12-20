"""認証 API。"""
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field

from app.api.deps import Conn, CurrentUser, client_ip, limit_by_ip, require_csrf_header
from app.api.schemas import InputModel, errors
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import ROLE_PERMISSIONS
from app.modules.auth import service

router = APIRouter(prefix="/auth", tags=["auth"])


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class MeOut(BaseModel):
    id: int
    email: str
    display_name: str
    role: str
    permissions: list[str]
    created_at: datetime


class PasswordIn(InputModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


def _cookie_kwargs() -> dict:
    return {"httponly": True, "secure": get_settings().cookie_secure, "samesite": "strict", "path": "/api/v1/auth"}


def _respond(response: Response, session: service.Session) -> TokenOut:
    s = get_settings()
    response.set_cookie(s.refresh_cookie_name, session.refresh_token, max_age=s.refresh_token_expire_days * 86400, **_cookie_kwargs())
    return TokenOut(access_token=session.access_token, expires_in=session.expires_in)


@router.post("/login", response_model=TokenOut, dependencies=[Depends(limit_by_ip("login", 10, 60))],
             responses=errors(401, 403, 423, 429))
async def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, response: Response, conn: Conn):
    """フォーム形式（username=メール, password）。/docs の Authorize ボタンからも使える。"""
    session = await service.login(conn, form.username, form.password, request.headers.get("user-agent"), client_ip(request))
    return _respond(response, session)


@router.post("/refresh", response_model=TokenOut, dependencies=[Depends(require_csrf_header)], responses=errors(401))
async def refresh(request: Request, response: Response, conn: Conn):
    s = get_settings()
    raw = request.cookies.get(s.refresh_cookie_name)
    if not raw:
        raise AppError(ErrorCode.AUTH_REFRESH_TOKEN_MISSING)
    try:
        session = await service.refresh(conn, raw, request.headers.get("user-agent"), client_ip(request))
    except AppError as e:
        e.headers = {**(e.headers or {}), "Set-Cookie": f"{s.refresh_cookie_name}=; Max-Age=0; Path=/api/v1/auth; HttpOnly; SameSite=strict"}
        raise
    return _respond(response, session)


@router.post("/logout", status_code=204, dependencies=[Depends(require_csrf_header)])
async def logout(request: Request, response: Response, conn: Conn):
    await service.logout(conn, request.cookies.get(get_settings().refresh_cookie_name))
    response.delete_cookie(get_settings().refresh_cookie_name, **_cookie_kwargs())


@router.get("/me", response_model=MeOut, responses=errors(401))
async def me(user: CurrentUser, conn: Conn):
    row = await conn.fetchrow("SELECT id, email, display_name, role, created_at FROM users WHERE id = $1", user.id)
    return {**dict(row), "permissions": sorted(p.value for p in ROLE_PERMISSIONS[row["role"]])}


@router.put("/password", status_code=204, responses=errors(400, 422))
async def change_password(data: PasswordIn, user: CurrentUser, response: Response, conn: Conn):
    await service.change_password(conn, user.id, data.current_password, data.new_password, user.ip)
    response.delete_cookie(get_settings().refresh_cookie_name, **_cookie_kwargs())
