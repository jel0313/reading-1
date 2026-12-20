"""
暗号まわりの部品集。

| 関数 | 用途 | 使っているもの |
|---|---|---|
| hash_password / verify_password | パスワード保存・照合 | bcrypt（遅いハッシュ） |
| validate_password_policy | パスワード強度チェック | 正規表現 |
| create_access_token / decode_access_token | アクセストークン | PyJWT |
| create_mfa_token / decode_mfa_token | 2FA 途中の一時トークン | PyJWT |
| generate_token / hash_token | リフレッシュ・メール認証などの不透明トークン | secrets, hashlib(SHA-256) |
| encrypt / decrypt | 後で元に戻す必要がある秘密（TOTP 鍵・Webhook 鍵）| AES-256-GCM (cryptography) |
| sign_payload / verify_signature | Webhook の HMAC 署名 | hmac, hashlib |

【ハッシュと暗号化の使い分け】
- 元の値が「二度と要らない」→ ハッシュ（パスワード・トークン）
- 元の値が「後で必要」→ 暗号化（TOTP の秘密鍵は検証のたびに必要）
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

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


def create_mfa_token(user_id: int) -> str:
    """パスワードは正しかったが 2FA コード待ち、という「途中状態」を表す短命トークン。"""
    return _jwt_encode({"sub": str(user_id), "type": "mfa"},
                       timedelta(minutes=get_settings().mfa_token_expire_minutes))


def decode_mfa_token(token: str) -> int:
    return int(_jwt_decode(token, "mfa")["sub"])


# ---------------------------------------------------------------- 不透明トークン
def generate_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- 暗号化 (AES-GCM)
def _aes() -> AESGCM:
    return AESGCM(bytes.fromhex(get_settings().encryption_key))


def encrypt(plaintext: str) -> str:
    """AES-256-GCM: 暗号化＋改ざん検知。nonce(12バイト) は毎回ランダムに作り、暗号文の前に付けて保存する。"""
    nonce = os.urandom(12)
    ct = _aes().encrypt(nonce, plaintext.encode(), None)
    return base64.b64encode(nonce + ct).decode()


def decrypt(token: str) -> str:
    raw = base64.b64decode(token)
    return _aes().decrypt(raw[:12], raw[12:], None).decode()


# ---------------------------------------------------------------- HMAC 署名 (Webhook)
def sign_payload(secret: str, body: bytes, timestamp: int | None = None) -> str:
    """
    Stripe 方式の署名ヘッダー: "t=<unix秒>,v1=<hex>"
    署名対象に timestamp を含めることで、古いリクエストの再送（リプレイ攻撃）を拒否できる。
    """
    ts = timestamp or int(time.time())
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def verify_signature(secret: str, body: bytes, header: str | None, tolerance_seconds: int = 300) -> None:
    if not header:
        raise AppError(ErrorCode.WEBHOOK_SIGNATURE_INVALID)
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        ts = int(parts["t"])
        sig = parts["v1"]
    except (ValueError, KeyError):
        raise AppError(ErrorCode.WEBHOOK_SIGNATURE_INVALID)
    if abs(time.time() - ts) > tolerance_seconds:
        raise AppError(ErrorCode.WEBHOOK_SIGNATURE_INVALID, "署名の有効期限が切れています。")
    expected = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    # == ではなく compare_digest（定数時間比較）。== だと一致する文字数で処理時間が変わり、推測される
    if not hmac.compare_digest(expected, sig):
        raise AppError(ErrorCode.WEBHOOK_SIGNATURE_INVALID)
