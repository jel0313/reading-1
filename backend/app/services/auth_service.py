"""
認証まわりのビジネスロジック。

【サービス層の役割】
- 「何をしてよいか」「どの順番でやるか」を決める場所。SQL はリポジトリに任せる。
- HTTP（Request/Response/Cookie）は知らない。だからテストしやすく、再利用しやすい。

【ログイン〜リフレッシュの流れ】 docs/ARCHITECTURE.md の図も参照
  login   : パスワード検証 → access(JWT) と refresh(ランダム文字列) を発行
  refresh : refresh を検証 → 古い refresh を失効させ、新しい refresh を発行（ローテーション）
            既に失効済みの refresh が来たら「盗まれて使い回された」とみなし、系列ごと失効
  logout  : refresh を失効
"""
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import asyncpg

from app.core import security
from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.repositories import audit_repo, token_repo, user_repo
from app.schemas.auth import RegisterRequest

logger = logging.getLogger(__name__)


@dataclass
class IssuedTokens:
    access_token: str
    expires_in: int
    refresh_token: str


async def register(conn: asyncpg.Connection, data: RegisterRequest, ip: str | None) -> asyncpg.Record:
    security.validate_password_policy(data.password, data.email)
    password_hash = security.hash_password(data.password)
    try:
        # トランザクション: ユーザー作成と監査ログを「両方成功 or 両方なし」にする
        async with conn.transaction():
            user = await user_repo.create(
                conn, email=data.email, password_hash=password_hash, display_name=data.display_name
            )
            await audit_repo.write(conn, action="user.register", user_id=user["id"], ip_address=ip)
    except asyncpg.UniqueViolationError:
        # 「SELECT で存在確認してから INSERT」だと、同時登録で両方通る可能性がある。
        # DB の UNIQUE 制約に任せて、違反したらエラーに変換するのが確実。
        raise AppError(ErrorCode.USER_EMAIL_ALREADY_EXISTS)
    return user


async def _issue_refresh_token(
    conn: asyncpg.Connection,
    user_id: int,
    family_id: uuid.UUID,
    user_agent: str | None,
    ip: str | None,
) -> tuple[str, uuid.UUID]:
    raw = security.generate_refresh_token()
    token_id = uuid.uuid4()
    expires_at = datetime.now(timezone.utc) + timedelta(days=get_settings().refresh_token_expire_days)
    await token_repo.create(
        conn,
        token_id=token_id,
        user_id=user_id,
        token_hash=security.hash_token(raw),
        family_id=family_id,
        expires_at=expires_at,
        user_agent=(user_agent or "")[:255],
        ip_address=ip,
    )
    return raw, token_id


async def login(
    conn: asyncpg.Connection, email: str, password: str, user_agent: str | None, ip: str | None
) -> IssuedTokens:
    s = get_settings()
    user = await user_repo.get_auth_by_email(conn, email)

    if user is None:
        # ユーザーが居なくても同じ重さの処理をして、応答時間で存在がバレないようにする
        security.verify_password(password, security.DUMMY_PASSWORD_HASH)
        await audit_repo.write(conn, action="auth.login_failed", user_id=None, ip_address=ip,
                               detail={"reason": "unknown_email"})
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS)

    now = datetime.now(timezone.utc)
    if user["locked_until"] and user["locked_until"] > now:
        retry_after = int((user["locked_until"] - now).total_seconds()) + 1
        raise AppError(ErrorCode.AUTH_ACCOUNT_LOCKED, headers={"Retry-After": str(retry_after)})

    if not security.verify_password(password, user["password_hash"]):
        await user_repo.register_failed_login(conn, user["id"], s.login_max_failed_attempts, s.login_lock_minutes)
        await audit_repo.write(conn, action="auth.login_failed", user_id=user["id"], ip_address=ip,
                               detail={"reason": "bad_password"})
        # 「パスワードが違う」「メールが存在しない」を区別せず同じエラーにする（ユーザー列挙対策）
        raise AppError(ErrorCode.AUTH_INVALID_CREDENTIALS)

    if not user["is_active"]:
        raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)

    async with conn.transaction():
        await user_repo.reset_failed_login(conn, user["id"])
        refresh, _ = await _issue_refresh_token(conn, user["id"], uuid.uuid4(), user_agent, ip)
        await audit_repo.write(conn, action="auth.login", user_id=user["id"], ip_address=ip)

    access, expires_in = security.create_access_token(user["id"], user["role"])
    return IssuedTokens(access, expires_in, refresh)


async def refresh(
    conn: asyncpg.Connection, raw_refresh: str, user_agent: str | None, ip: str | None
) -> IssuedTokens:
    reuse_detected_user: int | None = None

    async with conn.transaction():
        row = await token_repo.get_by_hash_for_update(conn, security.hash_token(raw_refresh))
        if row is None:
            raise AppError(ErrorCode.AUTH_TOKEN_INVALID)

        if row["revoked_at"] is not None:
            # 失効済みトークンの再利用 = 盗まれた可能性。同じ系列を全部失効させる。
            # ※ ここで raise するとトランザクションがロールバックされ、失効処理も消えてしまう。
            #    だから「フラグを立てて、トランザクションを正常終了させてから」raise する。
            await token_repo.revoke_family(conn, row["family_id"])
            await audit_repo.write(conn, action="auth.refresh_reuse_detected", user_id=row["user_id"],
                                   ip_address=ip, detail={"family_id": str(row["family_id"])})
            reuse_detected_user = row["user_id"]
        elif row["expires_at"] <= datetime.now(timezone.utc):
            raise AppError(ErrorCode.AUTH_TOKEN_EXPIRED)
        else:
            user = await user_repo.get_by_id(conn, row["user_id"])
            if user is None or not user["is_active"]:
                raise AppError(ErrorCode.AUTH_ACCOUNT_DISABLED)
            new_raw, new_id = await _issue_refresh_token(conn, user["id"], row["family_id"], user_agent, ip)
            await token_repo.revoke(conn, row["id"], replaced_by=new_id)

    if reuse_detected_user is not None:
        logger.warning("refresh token reuse detected", extra={"extra_fields": {"user_id": reuse_detected_user}})
        raise AppError(ErrorCode.AUTH_REFRESH_TOKEN_REUSED)

    access, expires_in = security.create_access_token(user["id"], user["role"])
    return IssuedTokens(access, expires_in, new_raw)


async def logout(conn: asyncpg.Connection, raw_refresh: str | None) -> None:
    if not raw_refresh:
        return  # 既にログアウト状態でもエラーにしない（冪等）
    async with conn.transaction():
        row = await token_repo.get_by_hash_for_update(conn, security.hash_token(raw_refresh))
        if row is not None:
            await token_repo.revoke(conn, row["id"])
            await audit_repo.write(conn, action="auth.logout", user_id=row["user_id"])


async def change_password(
    conn: asyncpg.Connection, user_id: int, email: str, current: str, new: str, ip: str | None
) -> None:
    current_hash = await user_repo.get_password_hash(conn, user_id)
    if current_hash is None or not security.verify_password(current, current_hash):
        raise AppError(ErrorCode.AUTH_WRONG_CURRENT_PASSWORD)
    security.validate_password_policy(new, email)
    async with conn.transaction():
        await user_repo.update_password(conn, user_id, security.hash_password(new))
        # パスワード変更時は、他の端末のセッションもすべて無効化する（乗っ取り対策）
        await token_repo.revoke_all_for_user(conn, user_id)
        await audit_repo.write(conn, action="auth.password_changed", user_id=user_id, ip_address=ip)
