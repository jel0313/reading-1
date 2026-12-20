# reading-1 — FastAPI を「読んで」学ぶ、大規模 EC マーケットプレイス

複数の出店者（ショップ）が商品を売る **EC マーケットプレイス** です。
実務の大規模システムで使われる仕組みを、**ORM を使わず生 SQL** で、すべてのファイルに日本語の解説コメント付きで実装しています。

```mermaid
flowchart LR
    B["ブラウザ"] --> N["Nginx"]
    N --> F["Next.js<br/>ストア / 出店者 / 管理画面"]
    N --> A["FastAPI<br/>API 103 本"]
    A --> P[("PostgreSQL")]
    A --> R[("Redis")]
    A --> S[("MinIO")]
    W["Worker<br/>ジョブ・Outbox"] --> P
    W --> M["Mailpit"]
    A -.-> PR["Prometheus"]
    A -.-> J["Jaeger"]
```

## 📚 ドキュメント

| ファイル | 内容 |
|---|---|
| **[docs/LEARNING.md](docs/LEARNING.md)** | 学ぶべきことのチェックリスト（どのファイルを読めばいいか付き）・読む順番・改造課題 |
| **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** | 図解：全体構成・購入フロー・在庫・状態遷移・認証・認可・イベント駆動・ER 図・ライブラリ一覧 |
| [docs/API_ENDPOINTS.md](docs/API_ENDPOINTS.md) | API 一覧（自動生成） |
| [docs/ERROR_CODES.md](docs/ERROR_CODES.md) | エラーコード一覧（自動生成） |
| [docs/PRODUCTION.md](docs/PRODUCTION.md) | 本番運用チェックリスト |

## 機能

| 分野 | 実装しているもの |
|---|---|
| **EC** | 商品（バリエーション・画像）・カテゴリ（木構造）・検索（あいまい検索・ファセット）・カート・クーポン・複数ショップ同時購入（ショップごとに注文分割）・決済（MockPay）・発送・返金・レビュー・売上分析・CSV 出力 |
| **DB（生 SQL）** | トランザクション・行ロック・`SKIP LOCKED`・楽観的ロック・再帰 CTE・ウィンドウ関数・`json_agg`・`UNNEST` 一括更新・キーセットページング・pg_trgm・部分インデックス |
| **同時実行** | 在庫の売り越し防止（5 人同時注文で成功 1 人をテストで確認）・デッドロック防止・冪等キー（二重注文防止） |
| **認証** | JWT + リフレッシュトークン（ローテーション・再利用検知）・メール認証・パスワードリセット・**2 段階認証（TOTP）**・**OAuth + PKCE**・セッション管理・アカウントロック・**API キー** |
| **認可** | マルチテナント（ショップ単位のデータ分離）・RBAC（owner / manager / staff + admin / support）・API キーの scope |
| **非同期・連携** | Transactional Outbox・ジョブキュー（指数バックオフ・デッドレター）・**WebSocket** リアルタイム通知（Redis Pub/Sub）・メール（Mailpit）・**署名付き Webhook 送受信** |
| **セキュリティ** | セキュリティヘッダー・CSP・CSRF・SSRF 対策・HMAC 署名検証・アップロード検証・レート制限（Redis + Nginx）・監査ログ |
| **運用・観測** | 構造化ログ・Prometheus・OpenTelemetry（Jaeger）・ヘルスチェック・機能フラグ・メンテナンスモード・グレースフルシャットダウン・CI |
| **エラー** | 70 種類以上のエラーコード・全エラー共通形式・request_id で追跡 |
| **テスト** | 実 PostgreSQL / Redis を使うテスト 59 件（並行注文・冪等性・署名・SSRF・WebSocket など） |

## 起動

### Docker Compose（おすすめ）

```bash
docker compose up --build
docker compose exec api python -m scripts.seed   # サンプルデータ
```

| URL | 内容 |
|---|---|
| http://localhost | ストア（ここから使う） |
| http://localhost/docs | API 仕様書（Swagger UI） |
| http://localhost:8025 | Mailpit（確認メール・注文メールが届く） |
| http://localhost:9001 | MinIO コンソール（minioadmin / minioadmin） |
| http://localhost:9090 | Prometheus |
| http://localhost:16686 | Jaeger（トレース） |

サンプルユーザー（パスワードはすべて `Password123`）:

| メール | 役割 |
|---|---|
| `carol@example.com` | 購入者（住所登録済み。クーポン `WELCOME10` が使える） |
| `alice@example.com` | ショップ「Alice Apparel」のオーナー |
| `bob@example.com` | 「Bob Foods」のオーナー ＋ Alice Apparel のスタッフ |
| `admin@example.com` | プラットフォーム管理者 |

**試してほしい流れ**: carol で購入 → MockPay で支払い → 別ブラウザの alice に**リアルタイム通知** → alice が発送 → carol に通知 → 配達完了後に carol がレビュー。

### ローカルで個別に起動

```bash
# 前提: PostgreSQL と Redis が起動している
cd backend
pip install -r requirements-dev.txt
cp .env.example .env
python -m app.infra.migrate && python -m scripts.seed
uvicorn app.main:app --reload          # API      http://localhost:8000/docs
python -m app.worker                   # ワーカー（別ターミナル）
pytest                                 # テスト（DB: shop_test, Redis: 15 番）

cd ../frontend
npm install
NEXT_PUBLIC_WS_URL=ws://localhost:8000 npm run dev   # http://localhost:3000
```

## ディレクトリ

```
backend/app/
  main.py               API の組み立て        worker.py  ワーカー
  core/                 設定・エラーコード・暗号・権限
  infra/                DB・Redis・キャッシュ・ジョブ・Outbox・ストレージ・メール・メトリクス・冪等キー
    migrations/         テーブル定義（SQL・コメントで設計意図を説明）
  api/                  認証/認可の依存関数・例外ハンドラ・ページング・SQL ヘルパー
  middleware/           request_id・セキュリティヘッダー・サイズ制限
  modules/              業務ごと: auth users shops catalog inventory cart coupons orders payments reviews notifications webhooks admin
backend/tests/          仕様書として読めるテスト
frontend/app/           ストア / 出店者（seller）/ 管理（admin）の画面
infra/                  nginx.conf・prometheus.yml
.github/workflows/      CI
```
