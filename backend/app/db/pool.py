"""
DB 接続プールの管理。

【使っているライブラリ】
- asyncpg: PostgreSQL 用の非同期ドライバ。ORM ではないので SQL を自分で書く。

【学習ポイント】
- 接続を毎回張ると遅い（TCP + 認証で数ms〜）。プールに接続を貯めて使い回す。
- プールはアプリ起動時に 1 回作り（lifespan）、終了時に閉じる。
- リクエストごとに 1 接続を「借りて」、終わったら「返す」（get_conn 依存関数）。
- SQL には必ずプレースホルダ（$1, $2 ...）で値を渡す。文字列連結は SQL インジェクションの原因。
"""
import json
from collections.abc import AsyncIterator

import asyncpg

from app.core.config import get_settings

_pool: asyncpg.Pool | None = None


async def _init_connection(conn: asyncpg.Connection) -> None:
    # JSONB 列を Python の dict として読み書きできるようにする
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def create_pool(dsn: str | None = None) -> asyncpg.Pool:
    global _pool
    s = get_settings()
    _pool = await asyncpg.create_pool(
        dsn or s.database_url,
        min_size=s.db_pool_min_size,
        max_size=s.db_pool_max_size,
        init=_init_connection,
        command_timeout=10,  # 1 クエリ 10 秒でタイムアウト（暴走クエリ対策）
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
    """
    FastAPI の依存関数（Depends(get_conn)）。
    yield の前が「前処理」、後が「後処理」。async with を抜けると接続がプールに返る。
    """
    async with get_pool().acquire() as conn:
        yield conn
