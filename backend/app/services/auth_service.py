"""
認証サービス。

  ログイン      パスワード検証 → アクセストークン(JWT 15分) + リフレッシュトークン(Cookie 7日)
  トークン更新   リフレッシュトークンを検証 → 古いものを失効して新しいものを発行（ローテーション）
                失効済みのリフレッシュトークンが来たら盗難とみなし、そのログインの系列(family)を全部失効
  ログアウト    系列を失効
  本人確認      リクエストの JWT / API キーから「誰か」（Actor）を決める（app/dependencies.py から呼ばれる）
"""
import hmac
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.permissions import ROLE_PERMISSIONS, Perm
from app.models.actor import Actor
from app.models.user import Session, User
from app.repositories import api_key_repository, audit_log_repository, refresh_token_repository, user_repository


# ---------------------------------------------------------------- 本人確認（すべてのリクエストで使う）
async def authenticate_access_token(conn: asyncpg.Connection, token: str, ip: str | None) -> Actor:
    payload = security.decode_access_token(token)      # 署名・期限が不正なら 401
    # JWT の中の role は信じず、DB の最新状態で判断する（無効化・権限変更を即時反映するため）
    user = await user_repository.find_by_id(conn, int(payload["sub"]))
    if user is None:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    if not user.is_active:
        raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)
    return Actor("user", user.id, user.display_name, user.role, frozenset(ROLE_PERMISSIONS[user.role]), ip, payload.get("sid"))


async def authenticate_api_key(conn: asyncpg.Connection, raw: str, ip: str | None) -> Actor:
    parts = raw.split("_", 2)  # 形式: nk_<prefix>_<secret>（secret 自体に "_" が含まれうるので最大 2 回だけ分割）
    if len(parts) != 3 or parts[0] != "nk":
        raise AppError(ErrorCode.AUTH_API_KEY_INVALID)
    key = await api_key_repository.find_credential_by_prefix(conn, parts[1])
    # compare_digest: 一致する文字数で処理時間が変わらない比較（タイミング攻撃対策）
    if key is None or key.revoked_at or not hmac.compare_digest(key.key_hash, security.hash_token(raw)):
        raise AppError(ErrorCode.AUTH_API_KEY_INVALID)
    await api_key_repository.touch(conn, key.id)
    return Actor("api_key", key.id, key.name, None, frozenset(Perm(s) for s in key.scopes), ip)


# ---------------------------------------------------------------- ログイン・トークン
async def _issue_session(conn: asyncpg.Connection, user_id: int, role: str, ua: str | None, ip: str | None,
                         family_id: uuid.UUID | None = None) -> Session:
    family_id = family_id or uuid.uuid4()    # 新しいログインなら新しい系列
    raw = security.generate_token(48)
    await refresh_token_repository.insert(
        conn, token_id=uuid.uuid4(), user_id=user_id, token_hash=security.hash_token(raw), family_id=family_id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=get_settings().refresh_token_expire_days),
        user_agent=(ua or "")[:255], ip=ip)
    access, expires_in = security.create_access_token(user_id, role, str(family_id))
    return Session(access, expires_in, raw)


async def login(conn: asyncpg.Connection, email: str, password: str, ua: str | None, ip: str | None) -> Session:
    s = get_settings()
    user = await user_repository.find_credential_by_email(conn, email)
    if user is None:
        security.dummy_verify(password)  # 存在しないメールでも同じ時間をかける（ユーザー列挙対策）
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS)
    now = datetime.now(timezone.utc)
    if user.locked_until and user.locked_until > now:
        raise AppError(ErrorCode.AUTH_ACCOUNT_LOCKED,
                       headers={"Retry-After": str(int((user.locked_until - now).total_seconds()) + 1)})
    if not security.verify_password(password, user.password_hash):
        await user_repository.record_failed_login(conn, user.id, s.login_max_failed_attempts, s.login_lock_minutes)
        await audit_log_repository.add(conn, "auth.login_failed", actor_id=user.id, ip=ip)
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS)
    if not user.is_active:
        raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)
    async with conn.transaction():
        await user_repository.reset_failed_login(conn, user.id)
        session = await _issue_session(conn, user.id, user.role, ua, ip)
        await audit_log_repository.add(conn, "auth.login", actor_id=user.id, ip=ip)
    return session


async def refresh(conn: asyncpg.Connection, raw: str, ua: str | None, ip: str | None) -> Session:
    reused = False
    async with conn.transaction():
        token = await refresh_token_repository.find_by_hash_for_update(conn, security.hash_token(raw))
        if token is None:
            raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
        if token.revoked_at is not None:
            await refresh_token_repository.revoke_family(conn, token.family_id)
            await audit_log_repository.add(conn, "auth.refresh_reuse_detected", actor_id=token.user_id, ip=ip)
            reused = True  # ここで raise するとロールバックされて失効処理が消えるので、確定後に raise する
        elif token.expires_at <= datetime.now(timezone.utc):
            raise AppError(ErrorCode.AUTH_TOKEN_EXPIRED)
        else:
            user = await user_repository.find_by_id(conn, token.user_id)
            if user is None or not user.is_active:
                raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)
            session = await _issue_session(conn, user.id, user.role, ua, ip, family_id=token.family_id)
            await refresh_token_repository.revoke(conn, token.id)
    if reused:
        raise AppError(ErrorCode.AUTH_REFRESH_TOKEN_REUSED)
    return session


async def logout(conn: asyncpg.Connection, raw: str | None) -> None:
    if raw:
        await refresh_token_repository.revoke_family_of(conn, security.hash_token(raw))


async def me(conn: asyncpg.Connection, actor: Actor) -> tuple[User, list[str]]:
    """(利用者, 持っている権限の一覧)。画面はこの権限を見てボタンを出し分ける。"""
    user = await user_repository.find_by_id(conn, actor.id)
    if user is None:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    return user, sorted(p.value for p in ROLE_PERMISSIONS[user.role])


async def change_password(conn: asyncpg.Connection, actor: Actor, current: str, new: str) -> None:
    user = await user_repository.find_credential_by_id(conn, actor.id)
    if user is None or not security.verify_password(current, user.password_hash):
        raise AppError(ErrorCode.AUTH_WRONG_CURRENT_PASSWORD)
    security.validate_password_policy(new, user.email)
    async with conn.transaction():
        await user_repository.update_password(conn, actor.id, security.hash_password(new))
        await refresh_token_repository.revoke_all_of_user(conn, actor.id)   # 他の端末のログインも切る
        await audit_log_repository.add(conn, "auth.password_changed", actor_id=actor.id, ip=actor.ip)
