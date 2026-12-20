"""
アプリ全体の設定（環境変数 → 型付き設定）。

【使っているライブラリ】pydantic-settings
- 環境変数や .env を読み、型変換・検証してくれる。
- 秘密情報はコードに書かず環境変数で渡す（12-Factor App の原則）。
- 設定ミス（秘密鍵が短い等）は起動時にエラーにして、本番事故を防ぐ。
"""
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

CsvList = Annotated[list[str], NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: Literal["development", "test", "production"] = "development"
    app_name: str = "Marketplace API"
    public_base_url: str = "http://localhost:3000"  # メール内リンクなどに使う「フロントの URL」
    api_base_url: str = "http://localhost:8000"

    # --- DB ---
    database_url: str = "postgresql://app:app@localhost:5432/shop"
    db_pool_min_size: int = 2
    db_pool_max_size: int = 20
    db_statement_timeout_ms: int = 5000  # 1 クエリの上限時間（暴走クエリが全体を巻き込むのを防ぐ）

    # --- Redis ---
    redis_url: str = "redis://localhost:6379/0"

    # --- 暗号鍵 ---
    jwt_secret: str = Field(min_length=32)
    # TOTP 秘密鍵や Webhook 秘密鍵を暗号化する鍵（32 バイトを hex 64 文字で）
    encryption_key: str = Field(min_length=64, max_length=64)
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "marketplace-api"
    jwt_audience: str = "marketplace-client"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 14
    mfa_token_expire_minutes: int = 5

    refresh_cookie_name: str = "refresh_token"
    cookie_secure: bool = False

    cors_origins: CsvList = ["http://localhost:3000"]
    allowed_hosts: CsvList = ["localhost", "127.0.0.1", "testserver", "backend", "api"]

    # --- セキュリティ ---
    max_body_bytes: int = 1_000_000
    max_upload_bytes: int = 5_000_000
    login_max_failed_attempts: int = 5
    login_lock_minutes: int = 15
    rate_limit_enabled: bool = True
    # Webhook の送信先に社内ネットワーク(127.0.0.1, 10.x 等)を許すか。本番は必ず False（SSRF 対策）
    webhook_allow_private_targets: bool = False
    # /metrics を見てよい IP（Prometheus サーバー等）。空なら制限なし（開発用）
    metrics_allowed_ips: CsvList = []

    # --- 業務設定 ---
    checkout_expire_minutes: int = 30
    free_shipping_threshold: int = 5000
    shipping_fee: int = 500
    tax_rate_percent: int = 10

    # --- 外部サービス ---
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_dir: str = "/tmp/marketplace-uploads"  # noqa: S108  開発用
    s3_endpoint_url: str = "http://localhost:9000"  # MinIO（サーバーから見たアドレス）
    s3_public_endpoint_url: str | None = None  # ブラウザから見たアドレス（署名付き URL 用。Docker 内外で異なるため）
    s3_bucket: str = "marketplace"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"

    mail_backend: Literal["console", "smtp", "memory"] = "console"
    smtp_host: str = "localhost"
    smtp_port: int = 1025  # Mailpit
    mail_from: str = "no-reply@marketplace.local"

    mockpay_webhook_secret: str = "whsec_mockpay_dev_secret_0123456789"
    oauth_mock_enabled: bool = True  # 開発用の「なんちゃって Google ログイン」

    otel_exporter_otlp_endpoint: str | None = None  # 設定するとトレースを送信（Jaeger 等）
    log_level: str = "INFO"

    @field_validator("cors_origins", "allowed_hosts", "metrics_allowed_ips", mode="before")
    @classmethod
    def split_csv(cls, v: object) -> object:
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
