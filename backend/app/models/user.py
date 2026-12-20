"""利用者・ログイン・API キーのモデル。"""
import uuid
from dataclasses import dataclass
from datetime import datetime

from app.models.base import Model


@dataclass
class User(Model):
    id: int
    email: str
    display_name: str
    role: str
    is_active: bool
    created_at: datetime


@dataclass
class UserCredential(Model):
    """ログインの確認に使う列だけ（パスワードのハッシュを含むので、API の応答には絶対に出さない）。"""
    id: int
    email: str
    role: str
    is_active: bool
    password_hash: str
    locked_until: datetime | None


@dataclass
class RefreshToken(Model):
    id: uuid.UUID
    user_id: int
    family_id: uuid.UUID        # 同じログインから続くトークンの系列（盗難を検知したら系列ごと無効化）
    expires_at: datetime
    revoked_at: datetime | None


@dataclass
class Session:
    """ログイン・トークン更新の結果。"""
    access_token: str
    expires_in: int
    refresh_token: str


@dataclass
class ApiKey(Model):
    id: int
    name: str
    prefix: str
    scopes: list[str]
    last_used_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


@dataclass
class ApiKeyCredential(Model):
    """API キーの確認に使う列（key_hash を含むので応答には出さない）。"""
    id: int
    name: str
    key_hash: str
    scopes: list[str]
    revoked_at: datetime | None


@dataclass
class IssuedApiKey(ApiKey):
    key: str = ""               # 平文のキー。発行直後の 1 回だけ利用者に見せる（DB にはハッシュしか残らない）
