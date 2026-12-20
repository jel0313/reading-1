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
from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds", "HTTP latency", ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5),
)
# ---- 監視システム固有のメトリクス（「監視システム自体」も監視する）----
SAMPLES_INGESTED = Counter("telemetry_samples_ingested_total", "Telemetry samples ingested", ["kind"])
ALARMS_RAISED = Counter("alarms_raised_total", "Alarms raised", ["alarm_type", "severity", "origin"])
ALARMS_SUPPRESSED = Counter("alarms_suppressed_total", "Alarms suppressed by root cause")
ALARMS_MASKED = Counter("alarms_masked_total", "Alarms raised under an active mask")
