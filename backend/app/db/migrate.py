"""
マイグレーションランナー。 使い方: python -m app.infra.migrate

適用済みファイル名を schema_migrations に記録し、未適用のものだけを 1 ファイル 1 トランザクションで流す。
複数のコンテナが同時に起動しても二重適用しないよう、アドバイザリロックで直列化する。
"""
import asyncio
import logging
from pathlib import Path

import asyncpg

from app.core.config import get_settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
LOCK_ID = 727274
logger = logging.getLogger(__name__)


async def run_migrations(dsn: str | None = None) -> list[str]:
    conn = await asyncpg.connect(dsn or get_settings().database_url)
    applied_now: list[str] = []
    try:
        await conn.execute("SELECT pg_advisory_lock($1)", LOCK_ID)
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (filename TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
        applied = {r["filename"] for r in await conn.fetch("SELECT filename FROM schema_migrations")}
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name in applied:
                continue
            async with conn.transaction():
                await conn.execute(path.read_text(encoding="utf-8"))
                await conn.execute("INSERT INTO schema_migrations (filename) VALUES ($1)", path.name)
            applied_now.append(path.name)
            logger.info("applied migration %s", path.name)
    finally:
        await conn.execute("SELECT pg_advisory_unlock($1)", LOCK_ID)
        await conn.close()
    return applied_now


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    print("applied:", asyncio.run(run_migrations()) or "(nothing)")
