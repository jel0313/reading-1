"""
ヘルスチェック API。

- /health/live  : プロセスが生きているか（DB は見ない）。コンテナの再起動判定に使う。
- /health/ready : リクエストを受けられるか（DB に繋がるか）。ロードバランサの振り分け判定に使う。
"""
from fastapi import APIRouter

from app.core.errors import AppError, ErrorCode
from app.db.pool import get_pool

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live():
    return {"status": "ok"}


@router.get("/ready")
async def ready():
    try:
        async with get_pool().acquire(timeout=2) as conn:
            await conn.fetchval("SELECT 1")
    except Exception:
        raise AppError(ErrorCode.DB_UNAVAILABLE)
    return {"status": "ok", "db": "ok"}
