"""
設定（環境変数 → 型付きの設定オブジェクト）。pydantic-settings を使う。

秘密情報（JWT_SECRET 等）はコードに書かず環境変数で渡す。
型・制約を付けておくと、設定ミスのまま起動して事故になるのを防げる（起動時にエラーになる）。
"""
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

CsvList = Annotated[list[str], NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: Literal["development", "test", "production"] = "development"
    app_name: str = "NOC Monitor API"

    database_url: str = "postgresql://app:app@localhost:5432/noc"
    db_pool_min_size: int = 2
    db_pool_max_size: int = 20
    db_statement_timeout_ms: int = 5000

    jwt_secret: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "noc-monitor"
    jwt_audience: str = "noc-console"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    refresh_cookie_name: str = "refresh_token"
    cookie_secure: bool = False

    cors_origins: CsvList = ["http://localhost:3000"]
    allowed_hosts: CsvList = ["localhost", "127.0.0.1", "testserver", "api"]
    metrics_allowed_ips: CsvList = []

    max_body_bytes: int = 2_000_000          # 取り込み API は 1 回で数千件送るので少し大きめ
    login_max_failed_attempts: int = 5
    login_lock_minutes: int = 15
    rate_limit_enabled: bool = True

    max_ingest_batch: int = 5000             # 1 リクエストで受け付ける観測データの最大件数
    log_level: str = "INFO"

    @field_validator("cors_origins", "allowed_hosts", "metrics_allowed_ips", mode="before")
    @classmethod
    def split_csv(cls, v: object) -> object:
        if isinstance(v, str):
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    @model_validator(mode="after")
    def check_production(self) -> "Settings":
        """本番で「開発用のまま」起動するのを防ぐ。危ない設定なら起動自体を失敗させる。"""
        if self.env == "production":
            if self.jwt_secret.startswith("dev-only"):
                raise ValueError("本番では JWT_SECRET を必ず設定してください（openssl rand -hex 32）。")
            if not self.cookie_secure:
                raise ValueError("本番では COOKIE_SECURE=true にしてください（HTTPS でだけ Cookie を送る）。")
        return self

    @property
    def is_production(self) -> bool:
        return self.env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
