"""
認証 API。

【ルーター層の役割】
- HTTP の世界（パス・クエリ・Cookie・ステータスコード）とサービス層をつなぐ「薄い」層。
- 入力の受け取り → サービス呼び出し → レスポンス整形 だけを書く。ビジネスロジックは書かない。
"""
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import Conn, CurrentActor, client_ip, rate_limit, require_csrf_header
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.repositories import user_repo
from app.schemas.auth import ChangePasswordRequest, RegisterRequest, TokenResponse
from app.schemas.common import error_responses
from app.schemas.user import UserOut
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_refresh_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        key=s.refresh_cookie_name,
        value=token,
        max_age=s.refresh_token_expire_days * 24 * 3600,
        httponly=True,  # JavaScript から document.cookie で読めない → XSS で盗まれにくい
        secure=s.cookie_secure,  # HTTPS のときだけ送る（本番は True 必須）
        samesite="strict",  # 他サイトからのリクエストには付けない → CSRF 対策
        path="/api/auth",  # この Cookie が送られるパスを最小限にする
    )


def _clear_refresh_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(
        s.refresh_cookie_name, path="/api/auth", httponly=True, secure=s.cookie_secure, samesite="strict"
    )


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("register", 5, 60))],
    responses=error_responses(409, 422, 429),
)
async def register(data: RegisterRequest, request: Request, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await auth_service.register(conn, data, client_ip(request)))


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(rate_limit("login", 10, 60))],
    responses=error_responses(401, 403, 423, 429),
)
async def login(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
    response: Response,
    conn: Conn,
):
    """
    OAuth2 の仕様に合わせて application/x-www-form-urlencoded で username/password を受け取る。
    （こうしておくと /docs の Authorize ボタンからそのままログインできる）
    username にはメールアドレスを入れる。
    """
    tokens = await auth_service.login(
        conn, form.username, form.password, request.headers.get("user-agent"), client_ip(request)
    )
    _set_refresh_cookie(response, tokens.refresh_token)
    return TokenResponse(access_token=tokens.access_token, expires_in=tokens.expires_in)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[Depends(require_csrf_header), Depends(rate_limit("refresh", 30, 60))],
    responses=error_responses(401, 403),
)
async def refresh(request: Request, response: Response, conn: Conn):
    raw = request.cookies.get(get_settings().refresh_cookie_name)
    if not raw:
        raise AppError(ErrorCode.AUTH_REFRESH_TOKEN_MISSING)
    try:
        tokens = await auth_service.refresh(conn, raw, request.headers.get("user-agent"), client_ip(request))
    except AppError as e:
        # 失敗したら Cookie も消す（ブラウザに無効なトークンを残さない）。
        # ※ 例外時は引数の response に付けた Cookie は使われないので、例外のヘッダーに載せる。
        #   エラーコード（EXPIRED / REUSED など）はそのまま返して、フロントが区別できるようにする。
        e.headers = {
            **(e.headers or {}),
            "Set-Cookie": f"{get_settings().refresh_cookie_name}=; Max-Age=0; Path=/api/auth; HttpOnly; SameSite=strict",
        }
        raise
    _set_refresh_cookie(response, tokens.refresh_token)
    return TokenResponse(access_token=tokens.access_token, expires_in=tokens.expires_in)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_csrf_header)])
async def logout(request: Request, response: Response, conn: Conn):
    await auth_service.logout(conn, request.cookies.get(get_settings().refresh_cookie_name))
    _clear_refresh_cookie(response)


@router.get("/me", response_model=UserOut, responses=error_responses(401))
async def me(actor: CurrentActor, conn: Conn):
    # asyncpg の Record は dict に変換してから返す（response_model で検証・整形される）
    return dict(await user_repo.get_by_id(conn, actor.id))


@router.put("/password", status_code=status.HTTP_204_NO_CONTENT, responses=error_responses(400, 401, 422))
async def change_password(data: ChangePasswordRequest, actor: CurrentActor, response: Response, conn: Conn):
    await auth_service.change_password(conn, actor.id, actor.email, data.current_password, data.new_password, actor.ip)
    _clear_refresh_cookie(response)
