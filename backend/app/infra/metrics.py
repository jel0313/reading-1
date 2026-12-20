"""
Prometheus メトリクス。

【メトリクスの種類】
- Counter  : 増える一方の数（リクエスト数・注文数）。Prometheus 側で rate() を取って「毎秒何件」を見る
- Histogram: 分布（レスポンス時間）。p95/p99 を計算できる
- Gauge    : 上下する値（WebSocket の接続数）

【ラベルの注意】
ラベルにユーザー ID や URL そのもの（/products/123）を入れると種類が無限に増えてメモリを食い潰す。
→ ルートのテンプレート（/products/{product_id}）を使う。
"""
from prometheus_client import Counter, Gauge, Histogram

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds", "HTTP latency", ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
CACHE_REQUESTS = Counter("cache_requests_total", "Cache lookups", ["result"])
JOBS_PROCESSED = Counter("jobs_processed_total", "Background jobs", ["type", "result"])
OUTBOX_PUBLISHED = Counter("outbox_events_published_total", "Outbox events", ["event_type"])
ORDERS_CREATED = Counter("orders_created_total", "Orders created")
PAYMENTS = Counter("payments_total", "Payment results", ["result"])
WS_CONNECTIONS = Gauge("websocket_connections", "Open websocket connections")
