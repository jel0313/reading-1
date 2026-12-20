"""認証 API（/api/v1/auth/*）。ルーターは「HTTP ⇔ サービス」の変換だけを行う薄い層。"""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import (
    Conn,
    CurrentUser,
    client_ip,
    limit_by_ip,
    limit_by_user,
    require_csrf_header,
)
from app.api.schemas import Message, errors
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.modules.auth import oauth, service
from app.modules.auth.schemas import (
    ChangePasswordIn,
    EmailIn,
    MfaCodeIn,
    MfaDisableIn,
    MfaLoginIn,
    MfaSetupOut,
    OAuthCallbackIn,
    OAuthStartOut,
    RecoveryCodesOut,
    RegisterIn,
    ResetPasswordIn,
    SessionOut,
    TokenIn,
    TokenOut,
)
from app.modules.users import repo as users_repo
from app.modules.users.schemas import UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


def _cookie_kwargs() -> dict:
    s = get_settings()
    return {"httponly": True, "secure": s.cookie_secure, "samesite": "strict", "path": "/api/v1/auth"}


def _set_refresh_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(s.refresh_cookie_name, token, max_age=s.refresh_token_expire_days * 86400, **_cookie_kwargs())


def _clear_cookie_header() -> str:
    s = get_settings()
    return f"{s.refresh_cookie_name}=; Max-Age=0; Path=/api/v1/auth; HttpOnly; SameSite=strict"


def _session_response(response: Response, session: service.Session) -> TokenOut:
    _set_refresh_cookie(response, session.refresh_token)
    return TokenOut(access_token=session.access_token, expires_in=session.expires_in)


def _ua(request: Request) -> str | None:
    return request.headers.get("user-agent")


@router.post("/register", response_model=UserOut, status_code=201,
             dependencies=[Depends(limit_by_ip("register", 5, 60))], responses=errors(409, 422, 429))
async def register(data: RegisterIn, request: Request, conn: Conn):
    """登録すると確認メールが送られる（開発環境では Mailpit で確認できる）。"""
    return dict(await service.register(conn, data, client_ip(request)))


@router.post("/verify-email", response_model=Message, responses=errors(400))
async def verify_email(data: TokenIn, conn: Conn):
    await service.verify_email(conn, data.token)
    return Message(message="メールアドレスを確認しました。")


@router.post("/resend-verification", response_model=Message, status_code=202,
             dependencies=[Depends(limit_by_ip("resend", 3, 300))])
async def resend_verification(data: EmailIn, conn: Conn):
    await service.resend_verification(conn, data.email)
    return Message(message="未確認のアカウントがあれば、確認メールを送信しました。")


@router.post("/login", response_model=TokenOut, dependencies=[Depends(limit_by_ip("login", 10, 60))],
             responses=errors(401, 403, 423, 429))
async def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, response: Response, conn: Conn):
    result = await service.login(conn, form.username, form.password, _ua(request), client_ip(request))
    if result.mfa_token:
        return TokenOut(mfa_required=True, mfa_token=result.mfa_token)
    return _session_response(response, result.session)  # type: ignore[arg-type]


@router.post("/login/mfa", response_model=TokenOut, dependencies=[Depends(limit_by_ip("login_mfa", 10, 60))],
             responses=errors(401, 429))
async def login_mfa(data: MfaLoginIn, request: Request, response: Response, conn: Conn):
    session = await service.login_mfa(conn, data.mfa_token, data.code, _ua(request), client_ip(request))
    return _session_response(response, session)


@router.post("/refresh", response_model=TokenOut,
             dependencies=[Depends(require_csrf_header), Depends(limit_by_ip("refresh", 60, 60))], responses=errors(401))
async def refresh(request: Request, response: Response, conn: Conn):
    raw = request.cookies.get(get_settings().refresh_cookie_name)
    if not raw:
        raise AppError(ErrorCode.AUTH_REFRESH_TOKEN_MISSING)
    try:
        session = await service.refresh(conn, raw, _ua(request), client_ip(request))
    except AppError as e:
        e.headers = {**(e.headers or {}), "Set-Cookie": _clear_cookie_header()}
        raise
    return _session_response(response, session)


@router.post("/logout", status_code=204, dependencies=[Depends(require_csrf_header)])
async def logout(request: Request, response: Response, conn: Conn):
    await service.logout(conn, request.cookies.get(get_settings().refresh_cookie_name))
    response.delete_cookie(get_settings().refresh_cookie_name, **_cookie_kwargs())


@router.get("/me", response_model=UserOut, responses=errors(401))
async def me(user: CurrentUser, conn: Conn):
    return dict(await users_repo.get(conn, user.user_id))


@router.put("/password", status_code=204, responses=errors(400, 422))
async def change_password(data: ChangePasswordIn, user: CurrentUser, response: Response, conn: Conn):
    await service.change_password(conn, user.user_id, user.email, data.current_password, data.new_password, user.ip)
    response.delete_cookie(get_settings().refresh_cookie_name, **_cookie_kwargs())


@router.post("/forgot-password", response_model=Message, status_code=202,
             dependencies=[Depends(limit_by_ip("forgot", 3, 300))])
async def forgot_password(data: EmailIn, conn: Conn):
    await service.forgot_password(conn, data.email)
    return Message(message="登録済みのメールアドレスであれば、再設定用のリンクを送信しました。")


@router.post("/reset-password", response_model=Message, responses=errors(400, 422))
async def reset_password(data: ResetPasswordIn, conn: Conn):
    await service.reset_password(conn, data.token, data.new_password)
    return Message(message="パスワードを再設定しました。再度ログインしてください。")


# ---- セッション管理（ログイン中の端末一覧） ----
@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(user: CurrentUser, conn: Conn):
    rows = await users_repo.list_sessions(conn, user.user_id)
    return [{**dict(r), "id": str(r["id"]), "current": str(r["id"]) == user.session_id} for r in rows]


@router.delete("/sessions/{session_id}", status_code=204, responses=errors(404))
async def revoke_session(session_id: uuid.UUID, user: CurrentUser, conn: Conn):
    if not await service.revoke_session(conn, user.user_id, session_id):
        raise AppError(ErrorCode.ROUTE_NOT_FOUND, "セッションが見つかりません。")


# ---- 2段階認証 ----
@router.post("/mfa/setup", response_model=MfaSetupOut, responses=errors(409))
async def mfa_setup(user: CurrentUser, conn: Conn):
    secret, uri = await service.mfa_setup(conn, user.user_id, user.email)
    return MfaSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/mfa/enable", response_model=RecoveryCodesOut,
             dependencies=[Depends(limit_by_user("mfa", 10, 300))], responses=errors(401, 409))
async def mfa_enable(data: MfaCodeIn, user: CurrentUser, conn: Conn):
    return RecoveryCodesOut(recovery_codes=await service.mfa_enable(conn, user.user_id, data.code))


@router.post("/mfa/disable", status_code=204, dependencies=[Depends(limit_by_user("mfa", 10, 300))],
             responses=errors(400, 401, 409))
async def mfa_disable(data: MfaDisableIn, user: CurrentUser, conn: Conn):
    await service.mfa_disable(conn, user.user_id, data.password, data.code)


# ---- OAuth ----
@router.get("/oauth/{provider}/start", response_model=OAuthStartOut)
async def oauth_start(provider: str, redirect_uri: str):
    return OAuthStartOut(authorize_url=await oauth.start(provider, redirect_uri))


@router.post("/oauth/{provider}/callback", response_model=TokenOut,
             dependencies=[Depends(limit_by_ip("oauth", 20, 60))], responses=errors(400))
async def oauth_callback(provider: str, data: OAuthCallbackIn, request: Request, response: Response, conn: Conn):
    info = await oauth.callback(provider, data.code, data.state)
    user = await service.resolve_oauth_user(conn, provider, info.subject, info.email, info.email_verified, info.name)
    if user["status"] != "active":
        raise AppError(ErrorCode.AUTH_ACCOUNT_SUSPENDED)
    if user["mfa_enabled"]:  # 外部ログインでも 2FA は省略しない
        from app.core.security import create_mfa_token

        return TokenOut(mfa_required=True, mfa_token=create_mfa_token(user["id"]))
    async with conn.transaction():
        session = await service.issue_session(conn, user["id"], user["role"], _ua(request), client_ip(request))
    return _session_response(response, session)
