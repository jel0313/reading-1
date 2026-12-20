# 学習チェックリスト

理解できた項目に `[x]` を付けていきましょう。各項目に **読むべきファイル** を書いています。
（パスは `backend/app/` からの相対パス。フロントは `frontend/` から）

## 進め方

```mermaid
flowchart LR
    A["① ARCHITECTURE.md<br/>の図を眺める"] --> B["② 動かす<br/>docker compose up"] --> C["③ 下の「読む順番」<br/>でコードを読む"] --> D["④ テストを読む<br/>(仕様書として)"] --> E["⑤ 改造課題"]
```

---

## 読む順番（おすすめルート）

| # | ファイル | ここで分かること |
|---|---|---|
| 1 | `main.py` | アプリの組み立て：ミドルウェア順・ルーター・運用エンドポイント |
| 2 | `infra/migrations/*.sql` | 扱うデータ。コメントに設計意図 |
| 3 | `core/errors.py` → `api/exception_handlers.py` | エラーが JSON になるまで |
| 4 | `api/deps.py` | 認証（JWT / API キー）と認可（RBAC・テナント） |
| 5 | `modules/catalog/`（router → service → repo） | 標準的な CRUD・検索・キャッシュ |
| 6 | `modules/inventory/service.py` | 同時実行制御（売り越し防止・デッドロック防止） |
| 7 | `modules/orders/`（pricing → state → service） | 最も複雑なトランザクション |
| 8 | `infra/idempotency.py` | 二重注文の防止 |
| 9 | `modules/payments/service.py` | 外部決済の Webhook・署名・重複排除 |
| 10 | `infra/outbox.py` → `infra/jobs.py` → `worker.py` | イベント駆動・非同期処理 |
| 11 | `modules/notifications/` | WebSocket・Redis Pub/Sub |
| 12 | `modules/webhooks/service.py` | 外部への送信・SSRF 対策・リトライ |
| 13 | `modules/auth/` | 2FA・OAuth・パスワードリセット |
| 14 | `tests/test_checkout.py` | 仕様をテストで確認 |
| 15 | `frontend/lib/api.ts` → `frontend/lib/notifications.tsx` | フロント側の認証・自動リフレッシュ・WebSocket |

---

## 1. Web システムの基礎

- [ ] HTTP メソッドと冪等性（GET/PUT/DELETE は冪等、POST は非冪等 → だから冪等キーが要る）
- [ ] ステータスコードの使い分け → `docs/ERROR_CODES.md`
- [ ] REST のリソース設計（`/shops/{id}/products/{id}/images`）→ `docs/API_ENDPOINTS.md`
- [ ] API バージョニング（`/api/v1`）→ `main.py build_api_router`
- [ ] Cookie 属性 `HttpOnly / Secure / SameSite / Path` → `modules/auth/router.py`
- [ ] 同一オリジンポリシーと CORS・プリフライト → `main.py`
- [ ] リバースプロキシと `X-Forwarded-For`・実クライアント IP → `infra/nginx.conf`, `api/deps.py client_ip`
- [ ] ETag / `If-None-Match` / 304 Not Modified → `modules/catalog/router.py product_detail`
- [ ] `Cache-Control`（公開商品は `public`、個人情報は `no-store`）→ `middleware/security_headers.py`
- [ ] gzip 圧縮 → `main.py GZipMiddleware`, `nginx.conf`
- [ ] multipart/form-data（ファイルアップロード）→ `catalog/router.py upload_image`
- [ ] ストリーミングレスポンス（巨大 CSV）→ `orders/router.py export_orders`
- [ ] WebSocket の仕組みと HTTP からのアップグレード → `notifications/router.py`, `nginx.conf`
- [ ] ヘルスチェック（liveness / readiness）→ `main.py`

## 2. FastAPI

- [ ] `APIRouter` の prefix と入れ子 `include_router` → `main.py`
- [ ] `Annotated[int, Query(ge=1, le=100)]` / `Path(ge=1)` / `Header(alias=…)`
- [ ] pydantic の `Field`・`field_validator`・`model_validator` → `catalog/schemas.py`, `coupons/router.py`
- [ ] `extra="forbid"`（マスアサインメント対策）→ `api/schemas.py InputModel`
- [ ] ジェネリックなレスポンスモデル `CursorPage[T]` → `api/schemas.py`
- [ ] `response_model` で余計な列を落とす（`password_hash` を返さない）
- [ ] 依存性注入 `Depends` とキャッシュ（1 リクエスト内で `get_conn` は 1 回だけ実行される）
- [ ] 依存関数ファクトリ（`shop_perm(Perm.X)`, `limit_by_ip(...)`）→ `api/deps.py`
- [ ] 依存関数でパスパラメータを受け取る（`shop_id`）→ `api/deps.py shop_perm`
- [ ] ルーター全体に掛ける依存（`dependencies=[Depends(maintenance_guard)]`）
- [ ] `lifespan`（起動・終了時の処理）→ `main.py`
- [ ] 例外ハンドラ（独自例外・バリデーション・404/405・DB 例外）→ `api/exception_handlers.py`
- [ ] ミドルウェア：`BaseHTTPMiddleware` と純粋 ASGI の違い → `middleware/`
- [ ] `JSONResponse` / `StreamingResponse` / `Response(status_code=304)` を直接返す
- [ ] WebSocket エンドポイント・`HTTPConnection`（HTTP と WS 共通の型）
- [ ] `UploadFile` / `File(...)`
- [ ] `StaticFiles` のマウント → `main.py`
- [ ] OAuth2PasswordBearer と /docs の Authorize ボタン
- [ ] 本番で /docs を無効化

## 3. データベース（生 SQL・PostgreSQL）

**基本**
- [ ] 接続プール・`statement_timeout`・`application_name` → `infra/db.py`
- [ ] プレースホルダ `$1`（SQL インジェクション対策）と「列名は許可リスト」→ `api/sql.py`
- [ ] `fetch / fetchrow / fetchval / execute / executemany / cursor` の使い分け
- [ ] `INSERT … RETURNING` / `UPDATE … RETURNING`
- [ ] UPSERT `INSERT … ON CONFLICT DO UPDATE / DO NOTHING` → `cart/router.py`, `infra/jobs.py`
- [ ] JSONB 列 → `product_variants.attributes`, `audit_logs.detail`
- [ ] 配列型と `= ANY($1)`、`UNNEST` → `inventory/service.py bulk_set`

**クエリ**
- [ ] `JOIN` / `LEFT JOIN`（メンバーでなければ NULL）
- [ ] `EXISTS` サブクエリ（在庫ありの絞り込み）→ `catalog/repo.py`
- [ ] 相関サブクエリ（件数・サムネイル）
- [ ] `json_agg` / `json_build_object` で N+1 問題を回避 → `catalog/repo.py VARIANTS_JSON`
- [ ] 再帰 CTE（カテゴリの子孫）→ `catalog/repo.py build_search_filters`
- [ ] CTE で INSERT/UPDATE の結果を使う → `inventory/service.py bulk_set`
- [ ] `DISTINCT ON` → `users/repo.py list_sessions`
- [ ] ウィンドウ関数 `COUNT(*) OVER()`・`RANK() OVER`・移動平均 → `shops/analytics.py`
- [ ] `COUNT(*) FILTER (WHERE …)` / `GROUP BY`
- [ ] `generate_series` で「0 件の日」も出す → `admin/router.py dashboard`
- [ ] `date_trunc` で日単位集計
- [ ] `ILIKE` と **LIKE ワイルドカードのエスケープ** → `catalog/repo.py escape_like`
- [ ] pg_trgm によるあいまい検索と GIN インデックス
- [ ] キーセット（カーソル）ページング・行値比較 `(a, b) < ($1, $2)` → `api/pagination.py`
- [ ] 動的 WHERE を安全に組み立てる → `api/sql.py Where`

**整合性・同時実行**
- [ ] トランザクションとロールバック → `orders/service.py checkout`
- [ ] 条件付き UPDATE で売り越し防止 → `inventory/service.py reserve`
- [ ] ロック順序を揃えてデッドロック防止（`sorted(items)`）
- [ ] `SELECT … FOR UPDATE`（行ロック）→ クーポン・リフレッシュトークン
- [ ] `FOR UPDATE SKIP LOCKED`（ジョブキュー）→ `infra/jobs.py`, `infra/outbox.py`
- [ ] 楽観的ロック（version 列）→ `catalog/repo.py update_with_version`
- [ ] 状態を条件にした UPDATE（`WHERE status = 現在値`）→ `orders/state.py`
- [ ] アドバイザリロック → `infra/migrate.py`
- [ ] UNIQUE 違反を捕まえて 409 にする（「先に SELECT」は競合に弱い）
- [ ] 1 文で完結するアトミックな更新（`count = count + 1`）
- [ ] トランザクション内で raise するとロールバックされる → `auth/service.py refresh` の工夫

**設計**
- [ ] 制約（NOT NULL / CHECK / UNIQUE / FK / 複数列 CHECK）
- [ ] 部分インデックス・部分ユニークインデックス → `addresses_one_default_per_user`
- [ ] citext（大文字小文字を区別しない）
- [ ] `ON DELETE CASCADE / SET NULL / RESTRICT`
- [ ] 論理削除（`deleted_at`）と物理削除の使い分け
- [ ] スナップショット（注文時点の価格・住所を保存）→ `order_items`, `orders.shipping_address`
- [ ] 意図的な非正規化（`min_price`, `rating_avg`）
- [ ] 台帳（`stock_movements`）で変更履歴を残す
- [ ] お金は整数で持つ・端数処理を決める → `orders/pricing.py`
- [ ] マイグレーションの仕組み → `infra/migrate.py`

## 4. 認証

- [ ] bcrypt とコスト・72 バイト制限・ダミーハッシュ（タイミング攻撃）→ `core/security.py`
- [ ] パスワードポリシー
- [ ] JWT の構造とクレーム（`sub/exp/iat/iss/aud/jti/sid`）・`alg` 固定
- [ ] アクセストークン / リフレッシュトークンの役割分担
- [ ] リフレッシュトークンのローテーションと再利用検知（family）
- [ ] セッション一覧・他端末ログアウト → `users/repo.py list_sessions`
- [ ] メール認証・パスワードリセット（使い捨てトークンをハッシュ保存・期限・1 回限り）
- [ ] ユーザー列挙対策（同じ応答・同じ時間）
- [ ] アカウントロック（423 + Retry-After）
- [ ] 2 段階認証 TOTP・リカバリーコード・リプレイ防止 → `auth/service.py`
- [ ] ハッシュと暗号化の使い分け（TOTP 秘密鍵は AES-GCM で暗号化）
- [ ] OAuth 2.0 Authorization Code Flow・state・PKCE → `auth/oauth.py`
- [ ] オープンリダイレクト対策（redirect_uri の許可リスト）
- [ ] 外部 ID とのアカウント連携（確認済みメールのみ）
- [ ] API キー（prefix で検索・全体をハッシュ比較・scope・失効・期限）→ `api/deps.py`, `shops/service.py`
- [ ] フロント: トークンをメモリに置く・自動リフレッシュ・同時リフレッシュの抑止 → `frontend/lib/api.ts`

## 5. 認可

- [ ] 401 と 403 の違い・存在を隠す 404
- [ ] RBAC（ロール → パーミッション）と「ロール名でなく権限でチェック」→ `core/permissions.py`
- [ ] マルチテナント（全クエリに `shop_id`）→ `shop_perm()`
- [ ] プラットフォームの役割（admin / support）とショップの役割（owner / manager / staff）の二層
- [ ] API キーの最小権限（危険な scope は付与不可）
- [ ] 人間専用 API（`CurrentUser`）と機械も使える API（`AnyActor`）
- [ ] 「画面でボタンを隠す」はセキュリティではない → `frontend/app/seller/[shopId]/layout.tsx`
- [ ] 監査ログ（誰が・何を・どこから・request_id）→ `infra/audit.py`

## 6. セキュリティ

- [ ] SQL インジェクション（プレースホルダ・許可リスト）
- [ ] XSS（React の自動エスケープ・CSP・トークンを localStorage に置かない）
- [ ] CSRF（SameSite=Strict + 独自ヘッダー必須）→ `api/deps.py require_csrf_header`
- [ ] WebSocket の Origin チェックとワンタイムチケット
- [ ] SSRF（Webhook 送信先の IP 検証・送信直前の再検証・リダイレクト不可）→ `webhooks/service.py`
- [ ] Webhook 受信の HMAC 署名検証・タイムスタンプ（リプレイ攻撃）・定数時間比較 → `core/security.py`
- [ ] ファイルアップロード：マジックナンバー判定・サイズ制限・ファイル名を UUID に → `catalog/service.py`
- [ ] パストラバーサル対策 → `infra/storage.py LocalStorage._path`
- [ ] セキュリティヘッダー一式 → `middleware/security_headers.py`
- [ ] TrustedHost・ボディサイズ制限
- [ ] レート制限（Redis 共有・Nginx でも二重に）
- [ ] 秘密情報は環境変数・設定の型チェック
- [ ] ログに秘密情報やクエリ文字列を出さない・エラーで内部情報を返さない
- [ ] `/metrics` を外部に出さない
- [ ] コンテナを root で動かさない
- [ ] ruff のセキュリティルール（`S` = bandit）→ `pyproject.toml`

## 7. 大規模システムの設計パターン

- [ ] モジュラーモノリス → `ARCHITECTURE.md §2`
- [ ] 純粋関数にドメインロジックを切り出す → `orders/pricing.py` と `tests/test_pricing.py`
- [ ] ステートマシン → `orders/state.py`
- [ ] Transactional Outbox → `infra/outbox.py`
- [ ] イベント駆動・Pub/Sub・購読者の登録（レジストリ）→ `modules/registry.py`
- [ ] ジョブキュー・指数バックオフ＋ジッター・デッドレター → `infra/jobs.py`
- [ ] 重複排除（dedupe_key・イベント ID・冪等キー）
- [ ] 「少なくとも 1 回」配信と受信側の冪等性
- [ ] 冪等キー → `infra/idempotency.py`
- [ ] Cache-Aside とキャッシュの無効化・Redis が落ちても止めない（劣化運転）→ `infra/cache.py`
- [ ] Strategy パターン（ストレージ・メール・OAuth プロバイダの差し替え）
- [ ] 機能フラグ・メンテナンスモード → `infra/flags.py`
- [ ] 外部決済連携（Webhook を正とする・金額照合・期限後入金の自動返金）
- [ ] 予約ジョブ ＋ 定期スイープの二重化 → `orders/service.py`
- [ ] ステートレスな API サーバー（台数を増やせる理由）

## 8. 運用・観測

- [ ] 構造化ログ（JSON）と request_id・trace_id → `core/logging.py`
- [ ] Prometheus メトリクス（Counter / Histogram / Gauge・ラベル設計）→ `infra/metrics.py`
- [ ] 分散トレーシング（OpenTelemetry → Jaeger）→ `infra/tracing.py`
- [ ] ヘルスチェックとコンテナのヘルスチェック → `docker-compose.yml`
- [ ] ワーカーのグレースフルシャットダウン（SIGTERM）→ `worker.py`
- [ ] 古いデータの定期削除 → `worker.py periodic`
- [ ] Nginx の役割 → `infra/nginx.conf`
- [ ] マルチステージビルド・非 root ユーザー → `Dockerfile`
- [ ] CI（サービスコンテナで本物の DB を使うテスト）→ `.github/workflows/ci.yml`
- [ ] 本番運用で気をつけること → `docs/PRODUCTION.md`

## 9. テスト

- [ ] 実 DB・実 Redis を使うテストとテストごとのデータ初期化 → `tests/conftest.py`
- [ ] 外部 HTTP の差し替え（RoutingTransport）
- [ ] ワーカー処理をテストで動かす（`process_all`）
- [ ] 並行処理のテスト（`asyncio.gather` で同時注文）→ `test_checkout.py`
- [ ] 時間に依存する処理のテスト（期限を過去にずらす）
- [ ] DNS の差し替え（monkeypatch）→ `test_platform.py`
- [ ] WebSocket のテスト（httpx-ws）
- [ ] 純粋関数の単体テスト → `test_pricing.py`

## 10. フロントエンド

- [ ] App Router のファイル構成と動的ルート `[id]`
- [ ] `layout.tsx` で共通 UI とデータを子ページに渡す（Context）→ `app/seller/[shopId]/layout.tsx`
- [ ] 認証状態の Context・ページ再読み込み時のセッション復元
- [ ] 冪等キーを画面表示時に 1 回だけ作る → `app/checkout/page.tsx`
- [ ] WebSocket の再接続（指数バックオフ）→ `lib/notifications.tsx`
- [ ] Authorization ヘッダー付きのファイルダウンロード → `lib/api.ts download`
- [ ] SVG で棒グラフ（ホバー・表で見る）→ `components/BarChart.tsx`
- [ ] Next.js の rewrites / CSP

---

## 改造課題

★ 簡単 〜 ★★★ 難しい。それぞれ「マイグレーション → repo → service → router → テスト → 画面」の順で。

1. ★ お気に入り（wishlist）機能：`wishlists` テーブル、追加・削除・一覧 API
2. ★ 商品一覧に「ショップで絞り込む」をフロントに追加（API は対応済み）
3. ★ 注文一覧 API に「期間で絞り込む」を追加
4. ★★ ポイント機能：注文金額の 1% を付与し、次回の支払いに使える（残高は台帳方式で）
5. ★★ 在庫が戻ったらメール通知（「入荷待ち」登録 → `inventory.changed` イベントを購読）
6. ★★ レビューに「参考になった」ボタン（同じ人は 1 回まで・集計列の非正規化）
7. ★★ PostgreSQL の Row Level Security（RLS）で、`SET app.shop_id` によるテナント分離を DB 側でも強制する
8. ★★ `/api/v2/products` を作り、レスポンス形式を変える（v1 は残し、`Deprecation` ヘッダーを付ける）
9. ★★★ 全文検索を Meilisearch / OpenSearch に切り出し、`product.*` イベントでインデックスを同期する
10. ★★★ 決済を Stripe のテストモードに置き換える（`PaymentProvider` の Strategy を追加）
11. ★★★ ジョブキューを Redis Streams か SQS に置き換え、`infra/jobs.py` のインターフェースはそのままにする
12. ★★★ 注文モジュールを別サービス（別プロセス・別 DB）に切り出し、Outbox のイベントで連携する
