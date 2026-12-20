"""
シンプルなレート制限（スライディングウィンドウ方式・メモリ内）。

【学習ポイント】
- ログイン API に総当たり（ブルートフォース）されるのを防ぐ。
- ここではプロセス内メモリに記録しているので、サーバーを複数台・複数プロセスで動かすと
  台ごとにカウントがばらばらになる。本番では Redis などの共有ストアに置くのが一般的。
- アカウントロック（users.failed_login_count）は「アカウント単位」、
  レート制限は「IP 単位」。両方あると、いろいろなメールを試す攻撃にも 1 アカウント狙いにも効く。
"""
import time
from collections import defaultdict, deque

from app.core.errors import AppError, ErrorCode


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def hit(self, key: str, limit: int, window_seconds: int) -> None:
        now = time.monotonic()
        q = self._hits[key]
        # ウィンドウより古い記録を捨てる
        while q and q[0] <= now - window_seconds:
            q.popleft()
        if len(q) >= limit:
            retry_after = int(window_seconds - (now - q[0])) + 1
            raise AppError(ErrorCode.RATE_LIMITED, headers={"Retry-After": str(retry_after)})
        q.append(now)

    def reset(self) -> None:
        self._hits.clear()


limiter = SlidingWindowRateLimiter()
