"""
認証サービス。

【ログインの流れ】
            ┌─ 2FA 無効 → access + refresh を発行
  password ─┤
            └─ 2FA 有効 → mfa_token(5分) を返す → /login/mfa でコード検証 → access + refresh

【セッション = リフレッシュトークンの family】
  ログインごとに family_id を発行し、ローテーションしても family_id は引き継ぐ。
  アクセストークンにも sid=family_id を入れるので「今使っているセッション」が分かる。
  「他の端末からログアウト」= その family を失効させる。
"""
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import asyncpg
import pyotp

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.infra import jobs
from app.infra.audit import audit
from app.infra.redis import get_redis
from app.modules.auth.schemas import RegisterIn
from app.modules.users import repo as users

logger = logging.getLogger(__name__)


@dataclass
class Session:
    access_token: str
    expires_in: int
    refresh_token: str
    token_id: uuid.UUID | None = None


@dataclass
class LoginResult:
    session: Session | None = None
    mfa_token: str | None = None


# ---------------------------------------------------------------- メール（ジョブで送る）
async def _send_link_email(conn: asyncpg.Connection, user_id: int, email: str, purpose: str) -> None:
    raw = security.generate_token()
    hours = 24 if purpose == "email_verify" else 1
    await users.create_one_time_token(conn, user_id, purpose, security.hash_token(raw),
                                      datetime.now(timezone.utc) + timedelta(hours=hours))
    base = get_settings().public_base_url
    if purpose == "email_verify":
        subject, body = "メールアドレスの確認", f"以下のリンクを開いて登録を完了してください（24時間有効）\n{base}/verify-email?token={raw}"
    else:
        subject = "パスワード再設定"
        body = (f"以下のリンクからパスワードを再設定してください（1時間有効）\n{base}/reset-password?token={raw}\n"
                "心当たりがない場合は無視してください。")
    # メールはジョブキューへ。API はメールサーバーの応答を待たずに返せる
    await jobs.enqueue(conn, "email.send", {"to": email, "subject": subject, "body": body})


# ---------------------------------------------------------------- 登録・メール認証
async def register(conn: asyncpg.Connection, data: RegisterIn, ip: str | None) -> asyncpg.Record:
    security.validate_password_policy(data.password, data.email)
    try:
        async with conn.transaction():
            user = await users.create(conn, email=data.email, password_hash=security.hash_password(data.password),
                                      display_name=data.display_name)
            await _send_link_email(conn, user["id"], user["email"], "email_verify")
            await audit(conn, "user.registered", actor_id=user["id"], ip=ip)
    except asyncpg.UniqueViolationError:
        raise AppError(ErrorCode.USER_EMAIL_ALREADY_EXISTS)
    return user


async def verify_email(conn: asyncpg.Connection, token: str) -> None:
    async with conn.transaction():
        user_id = await users.consume_one_time_token(conn, "email_verify", security.hash_token(token))
        if user_id is None:
            raise AppError(ErrorCode.AUTH_ONE_TIME_TOKEN_INVALID)
        await users.mark_email_verified(conn, user_id)


async def resend_verification(conn: asyncpg.Connection, email: str) -> None:
    user = await users.get_by_email(conn, email)
    # ユーザーが居ても居なくても同じレスポンスを返す（メールアドレスの登録有無を漏らさない）
    if user and user["email_verified_at"] is None:
        async with conn.transaction():
            await _send_link_email(conn, user["id"], user["email"], "email_verify")


# ---------------------------------------------------------------- セッション発行
async def issue_session(conn: asyncpg.Connection, user_id: int, role: str, ua: str | None, ip: str | None,
                        family_id: uuid.UUID | None = None) -> Session:
    family_id = family_id or uuid.uuid4()
    raw = security.generate_token(48)
    token_id = uuid.uuid4()
    await users.create_refresh_token(
        conn, token_id=token_id, user_id=user_id, token_hash=security.hash_token(raw), family_id=family_id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=get_settings().refresh_token_expire_days),
        user_agent=ua, ip=ip,
    )
    access, expires_in = security.create_access_token(user_id, role, str(family_id))
    return Session(access, expires_in, raw, token_id)


async def login(conn: asyncpg.Connection, email: str, password: str, ua: str | None, ip: str | None) -> LoginResult:
    s = get_settings()
    user = await users.get_auth(conn, email=email)
    if user is None:
        security.dummy_verify(password)  # 応答時間を揃える（ユーザー列挙対策）
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS)

    now = datetime.now(timezone.utc)
    if user["locked_until"] and user["locked_until"] > now:
        raise AppError(ErrorCode.AUTH_ACCOUNT_LOCKED,
                       headers={"Retry-After": str(int((user["locked_until"] - now).total_seconds()) + 1)})
    if not security.verify_password(password, user["password_hash"]):
        await users.register_failed_login(conn, user["id"], s.login_max_failed_attempts, s.login_lock_minutes)
        await audit(conn, "auth.login_failed", actor_id=user["id"], ip=ip)
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS)
    if user["status"] != "active":
        raise AppError(ErrorCode.AUTH_ACCOUNT_SUSPENDED)

    await users.reset_failed_login(conn, user["id"])
    if user["mfa_enabled"]:
        return LoginResult(mfa_token=security.create_mfa_token(user["id"]))
    async with conn.transaction():
        session = await issue_session(conn, user["id"], user["role"], ua, ip)
        await audit(conn, "auth.login", actor_id=user["id"], ip=ip)
    return LoginResult(session=session)


async def _verify_totp_or_recovery(conn: asyncpg.Connection, user: asyncpg.Record, code: str) -> bool:
    code = code.replace(" ", "").replace("-", "")
    if code.isdigit() and len(code) == 6 and user["totp_secret_enc"]:
        totp = pyotp.TOTP(security.decrypt(user["totp_secret_enc"]))
        # valid_window=1: 前後30秒のズレを許容（スマホの時計が少しずれていても通す）
        if totp.verify(code, valid_window=1):
            # 同じコードを 2 回使わせない（盗み見たコードの即時再利用＝リプレイ攻撃対策）
            if await get_redis().set(f"mfa:used:{user['id']}:{code}", "1", nx=True, ex=90):
                return True
        return False
    return await users.consume_recovery_code(conn, user["id"], security.hash_token(code.lower()))


async def login_mfa(conn: asyncpg.Connection, mfa_token: str, code: str, ua: str | None, ip: str | None) -> Session:
    user_id = security.decode_mfa_token(mfa_token)
    user = await users.get_auth(conn, user_id=user_id)
    if user is None or user["status"] != "active":
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    if not await _verify_totp_or_recovery(conn, user, code):
        s = get_settings()
        await users.register_failed_login(conn, user_id, s.login_max_failed_attempts, s.login_lock_minutes)
        raise AppError(ErrorCode.AUTH_MFA_INVALID_CODE)
    async with conn.transaction():
        session = await issue_session(conn, user["id"], user["role"], ua, ip)
        await audit(conn, "auth.login", actor_id=user["id"], ip=ip, detail={"mfa": True})
    return session


# ---------------------------------------------------------------- リフレッシュ・ログアウト
async def refresh(conn: asyncpg.Connection, raw: str, ua: str | None, ip: str | None) -> Session:
    reused_user: int | None = None
    async with conn.transaction():
        row = await users.get_refresh_for_update(conn, security.hash_token(raw))
        if row is None:
            raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
        if row["revoked_at"] is not None:
            # 失効済みトークンの再利用 = 盗難の疑い → 系列ごと失効。raise はトランザクション確定後に行う
            await users.revoke_family(conn, row["family_id"])
            await audit(conn, "auth.refresh_reuse_detected", actor_id=row["user_id"], ip=ip)
            reused_user = row["user_id"]
        elif row["expires_at"] <= datetime.now(timezone.utc):
            raise AppError(ErrorCode.AUTH_TOKEN_EXPIRED)
        else:
            user = await users.get(conn, row["user_id"])
            if user is None or user["status"] != "active":
                raise AppError(ErrorCode.AUTH_ACCOUNT_SUSPENDED)
            session = await issue_session(conn, user["id"], user["role"], ua, ip, family_id=row["family_id"])
            await users.revoke_refresh(conn, row["id"], replaced_by=session.token_id)
    if reused_user is not None:
        logger.warning("refresh token reuse", extra={"extra_fields": {"user_id": reused_user}})
        raise AppError(ErrorCode.AUTH_REFRESH_TOKEN_REUSED)
    return session


async def logout(conn: asyncpg.Connection, raw: str | None) -> None:
    if not raw:
        return
    async with conn.transaction():
        row = await users.get_refresh_for_update(conn, security.hash_token(raw))
        if row is not None:
            await users.revoke_family(conn, row["family_id"])


async def revoke_session(conn: asyncpg.Connection, user_id: int, family_id: uuid.UUID) -> bool:
    return await users.revoke_family(conn, family_id, user_id) > 0


# ---------------------------------------------------------------- パスワード
async def change_password(conn: asyncpg.Connection, user_id: int, email: str, current: str, new: str, ip: str | None) -> None:
    user = await users.get_auth(conn, user_id=user_id)
    if user["password_hash"] is None:
        raise AppError(ErrorCode.AUTH_PASSWORD_NOT_SET)
    if not security.verify_password(current, user["password_hash"]):
        raise AppError(ErrorCode.AUTH_WRONG_CURRENT_PASSWORD)
    security.validate_password_policy(new, email)
    async with conn.transaction():
        await users.set_password(conn, user_id, security.hash_password(new))
        await users.revoke_all_sessions(conn, user_id)
        await audit(conn, "auth.password_changed", actor_id=user_id, ip=ip)


async def forgot_password(conn: asyncpg.Connection, email: str) -> None:
    user = await users.get_by_email(conn, email)
    if user and user["status"] == "active":
        async with conn.transaction():
            await _send_link_email(conn, user["id"], user["email"], "password_reset")


async def reset_password(conn: asyncpg.Connection, token: str, new_password: str) -> None:
    async with conn.transaction():
        user_id = await users.consume_one_time_token(conn, "password_reset", security.hash_token(token))
        if user_id is None:
            raise AppError(ErrorCode.AUTH_ONE_TIME_TOKEN_INVALID)
        user = await users.get(conn, user_id)
        security.validate_password_policy(new_password, user["email"])
        await users.set_password(conn, user_id, security.hash_password(new_password))
        await users.mark_email_verified(conn, user_id)  # リンクを受け取れた = メールの所有者
        await users.revoke_all_sessions(conn, user_id)
        await audit(conn, "auth.password_reset", actor_id=user_id)


# ---------------------------------------------------------------- 2段階認証 (TOTP)
async def mfa_setup(conn: asyncpg.Connection, user_id: int, email: str) -> tuple[str, str]:
    user = await users.get(conn, user_id)
    if user["mfa_enabled"]:
        raise AppError(ErrorCode.AUTH_MFA_ALREADY_ENABLED)
    secret = pyotp.random_base32()
    # 確定前の秘密鍵は DB に入れず、Redis に 10 分だけ置く
    await get_redis().set(f"mfa:setup:{user_id}", secret, ex=600)
    uri = pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=get_settings().app_name)
    return secret, uri


async def mfa_enable(conn: asyncpg.Connection, user_id: int, code: str) -> list[str]:
    secret = await get_redis().get(f"mfa:setup:{user_id}")
    if not secret:
        raise AppError(ErrorCode.AUTH_MFA_SETUP_REQUIRED)
    if not pyotp.TOTP(secret).verify(code, valid_window=1):
        raise AppError(ErrorCode.AUTH_MFA_INVALID_CODE)
    codes = [f"{secrets.token_hex(4)}-{secrets.token_hex(4)}" for _ in range(10)]
    async with conn.transaction():
        await users.set_totp(conn, user_id, security.encrypt(secret))
        await users.replace_recovery_codes(conn, user_id, [security.hash_token(c.replace("-", "")) for c in codes])
        await audit(conn, "auth.mfa_enabled", actor_id=user_id)
    await get_redis().delete(f"mfa:setup:{user_id}")
    return codes


async def mfa_disable(conn: asyncpg.Connection, user_id: int, password: str, code: str) -> None:
    user = await users.get_auth(conn, user_id=user_id)
    if not user["mfa_enabled"]:
        raise AppError(ErrorCode.AUTH_MFA_NOT_ENABLED)
    if not security.verify_password(password, user["password_hash"]):
        raise AppError(ErrorCode.AUTH_WRONG_CURRENT_PASSWORD)
    if not await _verify_totp_or_recovery(conn, user, code):
        raise AppError(ErrorCode.AUTH_MFA_INVALID_CODE)
    async with conn.transaction():
        await users.set_totp(conn, user_id, None)
        await users.replace_recovery_codes(conn, user_id, [])
        await audit(conn, "auth.mfa_disabled", actor_id=user_id)


# ---------------------------------------------------------------- OAuth で取得したユーザーの解決
async def resolve_oauth_user(conn: asyncpg.Connection, provider: str, subject: str, email: str,
                             email_verified: bool, name: str) -> asyncpg.Record:
    """
    1. 既に連携済み(provider+subject) → そのユーザー
    2. 同じメールのユーザーが居る → 連携を追加（プロバイダがメール確認済みの場合のみ！）
       ※ 未確認メールで紐付けると、他人のメールを名乗ってアカウントを乗っ取れてしまう
    3. 居ない → 新規作成（パスワードなし）
    """
    async with conn.transaction():
        uid = await conn.fetchval("SELECT user_id FROM user_identities WHERE provider = $1 AND subject = $2", provider, subject)
        if uid:
            return await users.get(conn, uid)
        existing = await users.get_by_email(conn, email)
        if existing:
            if not email_verified:
                raise AppError(ErrorCode.AUTH_OAUTH_FAILED, "メールアドレスが確認されていないため連携できません。")
            user = existing
        else:
            user = await users.create(conn, email=email, password_hash=None, display_name=name[:50] or email.split("@")[0],
                                      email_verified=email_verified)
        await conn.execute("INSERT INTO user_identities (user_id, provider, subject, email) VALUES ($1, $2, $3, $4)",
                           user["id"], provider, subject, email)
        await audit(conn, "auth.oauth_linked", actor_id=user["id"], detail={"provider": provider})
        return user
