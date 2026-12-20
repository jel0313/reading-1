"""
アプリ全体の設定。

【学習ポイント】
- pydantic-settings は「環境変数 → 型付きの設定オブジェクト」に変換してくれるライブラリ。
- 秘密情報（JWT_SECRET, DB パスワード）はコードに書かず、環境変数や .env から読む。
- 型と制約（min_length など）を付けておくと、起動時に設定ミスで即座に落ちてくれる
  （＝本番で「秘密鍵が空のまま動いていた」という事故を防げる）。
"""
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- 実行環境 ---
    env: Literal["development", "test", "production"] = "development"
    app_name: str = "TaskBoard API"

    # --- DB ---
    # 例: postgresql://app:app@localhost:5432/taskboard
    database_url: str = "postgresql://app:app@localhost:5432/taskboard"
    db_pool_min_size: int = 1
    db_pool_max_size: int = 10

    # --- JWT ---
    # HS256 の鍵は最低 32 バイト以上のランダム値にする（`openssl rand -hex 32` などで生成）
    jwt_secret: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "taskboard-api"
    jwt_audience: str = "taskboard-client"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # --- Cookie（リフレッシュトークン用）---
    refresh_cookie_name: str = "refresh_token"
    # 本番（HTTPS）では必ず True。ローカルの http 開発時だけ False にする。
    cookie_secure: bool = False

    # --- CORS / Host ---
    # NoDecode: 環境変数を JSON として解釈させず、下の validator でカンマ区切りを分割する
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]
    allowed_hosts: Annotated[list[str], NoDecode] = ["localhost", "127.0.0.1", "testserver", "backend"]

    # --- セキュリティ ---
    max_body_bytes: int = 1_000_000  # 1MB を超えるリクエストボディは拒否
    login_max_failed_attempts: int = 5  # この回数連続で失敗したらアカウントロック
    login_lock_minutes: int = 15
    rate_limit_enabled: bool = True

    @field_validator("cors_origins", "allowed_hosts", mode="before")
    @classmethod
    def split_csv(cls, v: object) -> object:
        # 環境変数では "a,b,c" のようにカンマ区切りで渡せるようにする
        if isinstance(v, str) and not v.startswith("["):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    """設定は 1 回だけ読み込んでキャッシュする（毎リクエスト .env を読まないため）。"""
    return Settings()  # type: ignore[call-arg]
