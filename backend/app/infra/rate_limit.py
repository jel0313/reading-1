"""
レート制限（スライディングウィンドウ・プロセス内メモリ）。

この構成は「API サーバー 1 台・リクエスト/レスポンスのみ」なのでメモリで十分。
台数を増やす場合はカウントを Redis などに置かないと、台数分だけ制限が緩くなる（EC 版の ec-marketplace ブランチ参照）。
"""
import time
from collections import defaultdict, deque

from app.core.errors import AppError, ErrorCode

_hits: dict[str, deque[float]] = defaultdict(deque)


def hit(key: str, limit: int, window_seconds: int) -> None:
    now = time.monotonic()
    q = _hits[key]
    while q and q[0] <= now - window_seconds:
        q.popleft()
    if len(q) >= limit:
        raise AppError(ErrorCode.RATE_LIMITED, headers={"Retry-After": str(int(window_seconds - (now - q[0])) + 1)})
    q.append(now)


def reset() -> None:
    _hits.clear()
