# 本番運用で気をつけること（チェックリスト）

このリポジトリは学習用に「開発で動かしやすい」設定になっています。本番に出すなら以下を変更します。

## 設定・秘密情報

- [ ] `ENV=production`（/docs が無効になり、HSTS が付き、Webhook は https のみになる）
- [ ] `JWT_SECRET` と `ENCRYPTION_KEY` を `openssl rand -hex 32` で生成し、Secrets Manager 等で渡す
- [ ] `ENCRYPTION_KEY` を変えると既存の TOTP 秘密鍵・Webhook 秘密鍵が復号できなくなる → 鍵ローテーションの手順を用意する
- [ ] `COOKIE_SECURE=true`（HTTPS 必須）
- [ ] `MOCKPAY_WEBHOOK_SECRET` を本物の決済サービスの値に。`/mockpay/*` と `/oauth-mock/*` のルーターを無効化（`OAUTH_MOCK_ENABLED=false`）
- [ ] `WEBHOOK_ALLOW_PRIVATE_TARGETS=false` のまま
- [ ] `METRICS_ALLOWED_IPS` を監視サーバーの IP に限定
- [ ] DB ユーザーを「アプリ用（DML のみ）」と「マイグレーション用（DDL 可）」に分ける

## インフラ

- [ ] Nginx（またはロードバランサ）で TLS を終端し、HTTP → HTTPS リダイレクト
- [ ] uvicorn の `--forwarded-allow-ips` を Nginx の IP に限定（`*` だと X-Forwarded-For を偽装される）
- [ ] API は `docker compose up --scale api=3` のように台数で増やす（API はステートレスなので可能）
- [ ] ワーカーも複数台にできる（`SKIP LOCKED` で取り合わない）
- [ ] PostgreSQL: バックアップ・PITR・コネクション数の上限（API 台数 × `DB_POOL_MAX_SIZE` < `max_connections`）。多いなら PgBouncer
- [ ] Redis: 永続化（AOF）・メモリ上限と `maxmemory-policy`。キャッシュ用と Pub/Sub 用で分けてもよい
- [ ] 画像は S3 + CDN から配信

## 監視・アラート（例）

| 何を | どのメトリクス／ログ | しきい値の例 |
|---|---|---|
| エラー率 | `http_requests_total{status=~"5.."}` | 5 分間で 1% 超 |
| 遅延 | `http_request_duration_seconds` の p95 | 1 秒超 |
| デッドジョブ | 管理画面の「失敗ジョブ」/ `jobs_processed_total{result="dead"}` | 1 件以上 |
| Outbox の滞留 | 管理画面の「未配信イベント」 | 1000 件超（ワーカー停止の疑い） |
| 決済失敗 | `payments_total{result="failed"}` | 急増 |
| WebSocket 接続数 | `websocket_connections` | 想定の 2 倍 |

## データ保護

- [ ] ログに個人情報が出ていないか定期的に確認
- [ ] 監査ログの保存期間を決める
- [ ] 退会時の個人情報削除（注文履歴は法定保存期間があるので匿名化）
