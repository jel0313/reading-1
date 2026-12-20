"""
パスワードハッシュ・パスワードポリシー・JWT・リフレッシュトークンの処理。

【使っているライブラリ】
- bcrypt : パスワードを「元に戻せない＆わざと遅い」ハッシュにする。DB が漏れても平文が分からない。
- PyJWT  : JWT（JSON Web Token）の作成と検証。
- secrets: 暗号学的に安全な乱数（random モジュールは予測可能なので秘密値には使わない）。
- hashlib: リフレッシュトークンを DB に保存する前に SHA-256 でハッシュ化する。

【アクセストークンとリフレッシュトークン】
- アクセストークン（JWT, 15分）: API を呼ぶたびに Authorization: Bearer で送る。DB を見ずに検証できる。
  ＝速いが、発行後に取り消せない → だから寿命を短くする。
- リフレッシュトークン（ランダム文字列, 7日）: httpOnly Cookie に入れ、JS から読めないようにする。
  DB に（ハッシュで）保存するので、ログアウトや漏洩時に取り消せる。
"""
import hashlib
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode

# ---------------------------------------------------------------------------
# パスワード
# ---------------------------------------------------------------------------

# bcrypt は 72 バイトを超える部分を無視する仕様なので、それ以上は受け付けない
PASSWORD_MAX_BYTES = 72
PASSWORD_MIN_LENGTH = 10


def validate_password_policy(password: str, email: str | None = None) -> None:
    """パスワードの強度チェック。違反があれば理由をすべて details に入れて返す。"""
    problems: list[dict[str, Any]] = []
    if len(password) < PASSWORD_MIN_LENGTH:
        problems.append({"rule": "min_length", "message": f"{PASSWORD_MIN_LENGTH}文字以上にしてください。"})
    if len(password.encode("utf-8")) > PASSWORD_MAX_BYTES:
        problems.append({"rule": "max_bytes", "message": f"{PASSWORD_MAX_BYTES}バイト以下にしてください。"})
    if not re.search(r"[A-Za-z]", password):
        problems.append({"rule": "letter", "message": "英字を1文字以上含めてください。"})
    if not re.search(r"\d", password):
        problems.append({"rule": "digit", "message": "数字を1文字以上含めてください。"})
    local = email.split("@")[0].lower() if email else ""
    if len(local) >= 3 and local in password.lower():
        problems.append({"rule": "not_email", "message": "メールアドレスを含むパスワードは使えません。"})
    if problems:
        raise AppError(ErrorCode.PASSWORD_POLICY_VIOLATION, details=problems)


def hash_password(password: str) -> str:
    # gensalt() のコスト（デフォルト 12）を上げるほど遅く＝総当たりに強くなる
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    # bcrypt.checkpw は内部で定数時間比較を行う（タイミング攻撃対策）
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


# ユーザーが存在しないときも同じ時間だけ bcrypt を回すためのダミーハッシュ。
# これがないと「存在しないメールは即レス・存在するメールは遅い」ので、
# 応答時間からメールアドレスの登録有無がバレる（ユーザー列挙攻撃）。
DUMMY_PASSWORD_HASH = hash_password("dummy-password-for-timing-attack-0")


# ---------------------------------------------------------------------------
# JWT（アクセストークン）
# ---------------------------------------------------------------------------


def create_access_token(user_id: int, role: str) -> tuple[str, int]:
    """(トークン, 有効秒数) を返す。"""
    s = get_settings()
    now = datetime.now(timezone.utc)
    expires_in = s.access_token_expire_minutes * 60
    payload = {
        "sub": str(user_id),  # subject: 誰のトークンか（文字列にするのが仕様）
        "role": role,
        "type": "access",  # リフレッシュ用と取り違えないように種類を明記
        "iss": s.jwt_issuer,  # issuer: 発行者
        "aud": s.jwt_audience,  # audience: 想定受信者
        "iat": now,  # issued at
        "exp": now + timedelta(seconds=expires_in),  # expiration
        "jti": uuid.uuid4().hex,  # JWT ID（一意な ID）
    }
    token = jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)
    return token, expires_in


def decode_access_token(token: str) -> dict[str, Any]:
    s = get_settings()
    try:
        payload = jwt.decode(
            token,
            s.jwt_secret,
            # algorithms は必ずリストで固定する。
            # ヘッダーの alg を信用すると "alg: none" 攻撃などを受ける。
            algorithms=[s.jwt_algorithm],
            audience=s.jwt_audience,
            issuer=s.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError:
        raise AppError(ErrorCode.AUTH_TOKEN_EXPIRED)
    except jwt.InvalidTokenError:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    if payload.get("type") != "access":
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    return payload


# ---------------------------------------------------------------------------
# リフレッシュトークン（不透明なランダム文字列）
# ---------------------------------------------------------------------------


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    """
    DB にはトークンそのものではなくハッシュを保存する。
    DB が漏れても、ハッシュからは元のトークンを作れないので悪用できない。
    （ランダムで十分長い値なので、bcrypt のような遅いハッシュは不要で SHA-256 で良い）
    """
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
