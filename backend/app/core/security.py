"""
暗号まわりの部品集。

| 関数 | 用途 | 使っているもの |
|---|---|---|
| hash_password / verify_password | パスワード保存・照合 | bcrypt（遅いハッシュ） |
| validate_password_policy | パスワード強度チェック | 正規表現 |
| create_access_token / decode_access_token | アクセストークン | PyJWT |
| generate_token / hash_token | リフレッシュトークン・API キー | secrets, hashlib(SHA-256) |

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

# ---------------------------------------------------------------- パスワード
PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_BYTES = 72  # bcrypt の仕様上限


def validate_password_policy(password: str, email: str | None = None) -> None:
    problems: list[dict[str, Any]] = []
    if len(password) < PASSWORD_MIN_LENGTH:
        problems.append({"rule": "min_length", "message": f"{PASSWORD_MIN_LENGTH}文字以上にしてください。"})
    if len(password.encode()) > PASSWORD_MAX_BYTES:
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


def _bcrypt_rounds() -> int:
    # テストでは速度優先でコストを下げる（本番は 12 以上）
    return 4 if get_settings().env == "test" else 12


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(_bcrypt_rounds())).decode()


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode(), password_hash.encode())
    except ValueError:
        return False


# ユーザーが存在しない時も同じ時間 bcrypt を回し、応答時間で登録有無がバレないようにする
_DUMMY_HASH: str | None = None


def dummy_verify(password: str) -> None:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("dummy-password-0")
    verify_password(password, _DUMMY_HASH)


# ---------------------------------------------------------------- JWT
def _jwt_encode(payload: dict[str, Any], expires: timedelta) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {**payload, "iss": s.jwt_issuer, "aud": s.jwt_audience, "iat": now, "exp": now + expires,
               "jti": uuid.uuid4().hex}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def _jwt_decode(token: str, expected_type: str) -> dict[str, Any]:
    s = get_settings()
    try:
        payload = jwt.decode(
            token, s.jwt_secret, algorithms=[s.jwt_algorithm],  # alg は固定（alg:none 攻撃対策）
            audience=s.jwt_audience, issuer=s.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError:
        raise AppError(ErrorCode.AUTH_TOKEN_EXPIRED)
    except jwt.InvalidTokenError:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    if payload.get("type") != expected_type:
        raise AppError(ErrorCode.AUTH_TOKEN_INVALID)
    return payload


def create_access_token(user_id: int, role: str, session_id: str) -> tuple[str, int]:
    minutes = get_settings().access_token_expire_minutes
    token = _jwt_encode({"sub": str(user_id), "role": role, "sid": session_id, "type": "access"},
                        timedelta(minutes=minutes))
    return token, minutes * 60


def decode_access_token(token: str) -> dict[str, Any]:
    return _jwt_decode(token, "access")


# ---------------------------------------------------------------- 不透明トークン
def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
