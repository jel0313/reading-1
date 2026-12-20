"""
PostgreSQL 接続プール（asyncpg）。

- プールは起動時に 1 回作り、リクエストごとに 1 接続を借りて返す。
- statement_timeout をセッション設定にして、遅いクエリが接続を占有し続けるのを防ぐ。
- 値は必ずプレースホルダ $1, $2... で渡す（SQL インジェクション対策）。
"""
import json
from collections.abc import AsyncIterator

import asyncpg

from app.core.config import get_settings

_pool: asyncpg.Pool | None = None


async def _init_connection(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=lambda v: json.dumps(v, default=str), decoder=json.loads,
                              schema="pg_catalog")
    await conn.set_type_codec("json", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def create_pool(dsn: str | None = None) -> asyncpg.Pool:
    global _pool
    s = get_settings()
    _pool = await asyncpg.create_pool(
        dsn or s.database_url,
        min_size=s.db_pool_min_size,
        max_size=s.db_pool_max_size,
        init=_init_connection,
        server_settings={
            "statement_timeout": str(s.db_statement_timeout_ms),
            "application_name": "marketplace",  # pg_stat_activity でどのアプリの接続か分かる
        },
    )
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("DB pool is not initialized")
    return _pool


async def get_conn() -> AsyncIterator[asyncpg.Connection]:
    """FastAPI の依存関数。リクエスト終了時に接続がプールへ返る。"""
    async with get_pool().acquire() as conn:
        yield conn


def records(rows: list[asyncpg.Record]) -> list[dict]:
    return [dict(r) for r in rows]


def record(row: asyncpg.Record | None) -> dict | None:
    return dict(row) if row is not None else None
