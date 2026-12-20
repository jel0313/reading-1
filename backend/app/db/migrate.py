"""
シンプルなマイグレーションランナー。

使い方:  python -m app.db.migrate

【学習ポイント】
- 実務では Alembic などのツールを使うことが多いが、中身はこれと同じ考え方:
  「適用済みのファイル名を schema_migrations テーブルに記録し、未適用のものだけ順に流す」。
- 1 ファイルを 1 トランザクションで流すので、途中で失敗しても中途半端な状態にならない。
- 一度適用したファイルは編集しない。変更は新しい番号のファイルを追加する。
"""
import asyncio
import logging
from pathlib import Path

import asyncpg

from app.core.config import get_settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
logger = logging.getLogger(__name__)


async def run_migrations(dsn: str | None = None) -> list[str]:
    conn = await asyncpg.connect(dsn or get_settings().database_url)
    applied_now: list[str] = []
    try:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                filename   TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        # 複数プロセスが同時に起動しても二重適用しないように、アドバイザリロックを取る
        await conn.execute("SELECT pg_advisory_lock(727274)")
        applied = {r["filename"] for r in await conn.fetch("SELECT filename FROM schema_migrations")}
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name in applied:
                continue
            sql = path.read_text(encoding="utf-8")
            async with conn.transaction():
                await conn.execute(sql)
                await conn.execute("INSERT INTO schema_migrations (filename) VALUES ($1)", path.name)
            applied_now.append(path.name)
            logger.info("applied migration %s", path.name)
        await conn.execute("SELECT pg_advisory_unlock(727274)")
    finally:
        await conn.close()
    return applied_now


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    done = asyncio.run(run_migrations())
    print("applied:", done or "(nothing to apply)")
