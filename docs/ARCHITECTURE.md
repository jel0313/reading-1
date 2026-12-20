# アーキテクチャ（図で全体像をつかむ）

まずこのページの図を眺めてから、コードを読んでください。図はすべて GitHub 上でそのまま描画されます。

---

## 1. システム全体

```mermaid
flowchart LR
    B["ブラウザ"] --> N["Nginx<br/>入口・振り分け・gzip・レート制限"]
    N -- "/ (画面)" --> F["Next.js"]
    N -- "/api/* ・ WebSocket" --> A["FastAPI (API)<br/>×N 台に増やせる"]
    A --> P[("PostgreSQL<br/>業務データ・ジョブキュー・Outbox")]
    A --> R[("Redis<br/>キャッシュ・レート制限・Pub/Sub")]
    A --> S[("MinIO / S3<br/>商品画像")]
    W["Worker<br/>(別プロセス)"] --> P
    W --> R
    W --> M["Mailpit / SMTP<br/>メール"]
    W --> X["外部サービス<br/>ショップの Webhook 受信先"]
    W -. "決済通知 (MockPay)" .-> A
    A -. "メトリクス" .-> PR["Prometheus"]
    A -. "トレース" .-> J["Jaeger"]
```

| 箱 | 役割 | 「なぜ必要か」 |
|---|---|---|
| Nginx | 入口。URL で振り分け | 1 つのドメインで画面と API を出す。TLS 終端・静的配信・前段の防御 |
| FastAPI | リクエストを処理して即返す | 遅い処理はワーカーに任せ、API は速く返すことに専念 |
| Worker | 非同期処理（メール・Webhook・期限切れ処理） | 遅い／失敗しうる処理を API から切り離す。リトライできる |
| PostgreSQL | 正しいデータの置き場所 | トランザクション・制約・ロックで「整合性」を守る |
| Redis | 速いけど消えてもよいデータ | キャッシュ、複数台で共有するカウンタ、サーバー間の通知 |
| MinIO | ファイル置き場（S3 互換） | DB に画像を入れない。署名付き URL でブラウザが直接取得 |

---

## 2. モジュラーモノリス（コードの分け方）

1 つのアプリ（モノリス）だが、中身は**業務ごとのモジュール**に分かれている。
将来マイクロサービスに分割するときも、モジュール単位で切り出せる。

```mermaid
flowchart TB
    subgraph modules["app/modules/（業務ごと）"]
        direction LR
        m1["auth / users / shops"]
        m2["catalog / inventory"]
        m3["cart / coupons / orders / payments"]
        m4["reviews / notifications / webhooks / admin"]
    end
    subgraph api["app/api/（HTTP 共通部品）"]
        deps["deps.py<br/>認証・認可・レート制限"]
        handlers["exception_handlers.py / pagination.py / sql.py"]
    end
    subgraph infra["app/infra/（技術的な基盤）"]
        i1["db / redis / cache"]
        i2["jobs / outbox / idempotency"]
        i3["storage / mailer / http"]
        i4["metrics / tracing / audit / flags"]
    end
    core["app/core/<br/>設定・エラー・暗号・権限"]
    modules --> api --> infra --> core
    modules --> infra
```

各モジュールの中は、v1 と同じ 3 層です。

| ファイル | 書くこと | 書かないこと |
|---|---|---|
| `router.py` | URL・入力・出力・ステータスコード | SQL・業務ルール |
| `service.py` | 業務ルール・権限・トランザクション・イベント発行 | HTTP |
| `repo.py` | SQL | 権限・HTTP |
| `schemas.py` | 入出力の型（pydantic） | ロジック |
| `handlers.py` | イベントの購読者（「注文が入ったら○○する」） | — |

小さいモジュール（cart, coupons, reviews など）は `router.py` 1 枚にまとめています。

---

## 3. 1 リクエストの一生

```mermaid
sequenceDiagram
    autonumber
    participant C as ブラウザ
    participant NG as Nginx
    participant MW as ミドルウェア群
    participant D as Depends
    participant R as ルーター
    participant S as サービス
    participant DB as PostgreSQL

    C->>NG: GET /api/v1/orders
    NG->>MW: X-Request-ID を付けて転送
    Note over MW: RequestContext（ID・ログ・メトリクス）<br/>→ SecurityHeaders → GZip → CORS<br/>→ TrustedHost → BodySize
    MW->>D: maintenance_guard → get_conn → get_actor（JWT 検証＋DB で状態確認）
    D->>R: Actor を渡す
    R->>S: list_orders(user_id=…)
    S->>DB: SQL（カーソルページング）
    DB-->>S: 行
    S-->>R: dict
    R-->>MW: response_model で整形
    MW-->>C: セキュリティヘッダー・X-Request-ID 付き
```

エラー時は、どこで `raise AppError(...)` しても `exception_handlers.py` が `{"error": {...}}` に変換します。

---

## 4. 認証

### 4-1. ログイン（2 段階認証あり）

```mermaid
sequenceDiagram
    participant B as ブラウザ
    participant A as API
    participant DB as DB
    participant R as Redis

    B->>A: POST /auth/login (email, password)
    A->>DB: bcrypt で照合・失敗回数チェック
    alt 2FA 無効
        A-->>B: access_token + Set-Cookie: refresh_token(httpOnly)
    else 2FA 有効
        A-->>B: mfa_required: true, mfa_token(5分)
        B->>A: POST /auth/login/mfa (mfa_token, 6桁コード)
        A->>DB: 暗号化された TOTP 秘密鍵を復号して検証
        A->>R: 使ったコードを 90 秒記録（リプレイ防止）
        A-->>B: access_token + refresh_token
    end
```

### 4-2. トークンの使い分け

| | アクセストークン | リフレッシュトークン |
|---|---|---|
| 形式 | JWT（署名付き JSON） | ランダム文字列 |
| 寿命 | 15 分 | 14 日 |
| 置き場所 | ブラウザのメモリ | httpOnly Cookie（JS から読めない） |
| サーバー側 | 保存しない（署名で検証） | ハッシュを DB に保存 → 失効できる |
| 使い道 | 毎回の API 呼び出し | アクセストークンの再発行 |

リフレッシュのたびに新しいトークンに交換（ローテーション）。**使用済みのトークンが再び使われたら盗難とみなして、そのログインの系列（family）を丸ごと失効**させます。

### 4-3. OAuth（外部 ID でログイン）+ PKCE

```mermaid
sequenceDiagram
    participant B as ブラウザ
    participant A as API
    participant R as Redis
    participant I as IdP（Google 等／開発ではモック）

    B->>A: GET /auth/oauth/mock/start?redirect_uri=…
    A->>A: state と code_verifier を生成
    A->>R: state → {verifier, redirect_uri} を 10 分保存
    A-->>B: authorize_url（code_challenge = SHA256(verifier)）
    B->>I: ログイン・同意
    I-->>B: redirect_uri?code=…&state=…
    B->>A: POST /auth/oauth/mock/callback {code, state}
    A->>R: state を取り出して削除（使い捨て・CSRF 対策）
    A->>I: code + code_verifier でトークン交換（PKCE）
    I-->>A: ユーザー情報（sub, email）
    A->>A: 連携済み？ → 同じメール？（確認済みメールのみ連携）→ 新規作成
    A-->>B: access_token + refresh_token
```

---

## 5. 認可（マルチテナント + RBAC）

```mermaid
flowchart TD
    A["リクエスト"] --> K{"X-API-Key?"}
    K -- "あり" --> KS{"キーのショップ = URL のショップ？"}
    KS -- "違う" --> N404["404 SHOP_NOT_FOUND（存在を隠す）"]
    KS -- "同じ" --> SC{"scope に権限がある？"}
    SC -- "ない" --> E1["403 API_KEY_SCOPE_DENIED"]
    K -- "なし" --> J{"JWT が有効？"}
    J -- "無効" --> E401["401"]
    J -- "有効" --> ST{"ユーザーが active？"}
    ST -- "停止" --> E2["403 AUTH_ACCOUNT_SUSPENDED"]
    ST -- "OK" --> M{"ショップのメンバー？（admin は全ショップ可）"}
    M -- "いいえ" --> N404
    M -- "はい" --> P{"ロールに必要な権限がある？"}
    P -- "ない" --> E3["403 SHOP_PERMISSION_DENIED"]
    P -- "ある" --> OK["実行（監査ログに記録）"]
    SC -- "ある" --> OK
```

| 権限 | owner | manager | staff | API キーに付与 |
|---|:-:|:-:|:-:|:-:|
| product:read / product:write | ✅ | ✅ | ✅ | ✅ |
| inventory:write | ✅ | ✅ | ✅ | ✅ |
| order:read / order:fulfill | ✅ | ✅ | ✅ | ✅ |
| order:refund | ✅ | ✅ | ❌ | ❌（危険な操作） |
| coupon:manage / webhook:manage / analytics:read | ✅ | ✅ | ❌ | ❌ |
| member:manage / apikey:manage / shop:update | ✅ | ❌ | ❌ | ❌ |

定義は `app/core/permissions.py`、チェックは `app/api/deps.py` の `shop_perm()`。

---

## 6. 購入フロー（いちばん大事な図）

```mermaid
sequenceDiagram
    autonumber
    participant B as 購入者
    participant A as API
    participant DB as PostgreSQL
    participant W as Worker
    participant P as 決済サービス（MockPay）

    B->>A: POST /checkout（Idempotency-Key 付き）
    A->>DB: idempotency_keys に INSERT（同じキーなら保存済みの結果を返す）
    rect rgb(240, 245, 255)
    Note over A,DB: 1 トランザクション
    A->>DB: クーポンを FOR UPDATE でロック・検証
    A->>DB: 在庫を確保（variant_id 順に条件付き UPDATE）
    A->>DB: checkout + ショップごとの orders + order_items
    A->>DB: カートを空に・outbox に order.created
    A->>DB: 30 分後の「期限切れ処理」ジョブを予約
    end
    A-->>B: checkout（pending_payment）
    B->>A: POST /checkouts/{id}/pay
    A-->>B: 決済ページの URL
    B->>P: 支払う
    P->>W: （ジョブ）
    W->>A: POST /payments/webhooks/mockpay（HMAC 署名付き）
    A->>A: 署名・タイムスタンプ検証
    A->>DB: payment_events に INSERT（重複なら何もしない）
    A->>DB: 金額照合 → orders を paid に → 在庫を確定（reserved → on_hand を減らす）
    A->>DB: outbox に order.paid
    W->>DB: outbox を読む → 通知・メール・ショップへの Webhook ジョブを作成
    W-->>B: WebSocket で「お支払いが完了しました」
```

### 在庫の 3 つの数字

```mermaid
stateDiagram-v2
    direction LR
    [*] --> 販売可能: 入荷（on_hand +）
    販売可能 --> 確保済み: 注文確定 reserve（reserved +）
    確保済み --> 販売可能: キャンセル・期限切れ release（reserved −）
    確保済み --> 出荷済み: 支払い完了 commit（on_hand −, reserved −）
    出荷済み --> 販売可能: 返金 restock（on_hand +）
```

`販売可能数 = on_hand − reserved`。DB の CHECK 制約で `reserved <= on_hand` と `on_hand >= 0` を保証しています。

### 注文の状態遷移（ステートマシン）

```mermaid
stateDiagram-v2
    [*] --> pending_payment
    pending_payment --> paid: 決済 Webhook
    pending_payment --> cancelled: 購入者キャンセル / 期限切れ
    paid --> processing: 出店者
    paid --> shipped: 出店者
    paid --> refunded: キャンセル（返金）
    processing --> shipped
    processing --> refunded
    shipped --> delivered
    delivered --> [*]
    cancelled --> [*]
    refunded --> [*]
```

`app/modules/orders/state.py` の `TRANSITIONS` 表がすべて。ここにない遷移は `409 ORDER_INVALID_TRANSITION`。

---

## 7. イベント駆動（Transactional Outbox）

```mermaid
flowchart LR
    subgraph TX["1 トランザクション"]
        O["orders を UPDATE"] --- E["outbox_events に INSERT<br/>order.paid"]
    end
    E --> RL["Worker: relay_once()<br/>SELECT … FOR UPDATE SKIP LOCKED"]
    RL --> J1["job: 購入者に通知"]
    RL --> J2["job: 確認メール"]
    RL --> J3["job: ショップの Webhook"]
    RL --> J4["job: 商品キャッシュ削除"]
    J1 --> WS["Redis Pub/Sub → WebSocket"]
    J3 --> D["webhook_deliveries<br/>失敗したら指数バックオフで再送"]
```

- **なぜ Outbox?** 「注文は確定したのに通知が飛ばない」「通知は飛んだのに注文はロールバック」を防ぐ。
- **なぜ購読者ごとにジョブ?** メール送信が失敗しても、通知や Webhook は影響を受けず、失敗したものだけ再試行される。

### ジョブのライフサイクル

```mermaid
stateDiagram-v2
    [*] --> queued: enqueue()
    queued --> running: ワーカーが取得（SKIP LOCKED）
    running --> succeeded: 成功
    running --> queued: 失敗 → run_at = now + 2^attempts 秒
    running --> dead: max_attempts 回失敗（デッドレター）
    dead --> queued: 管理画面から再実行
    running --> queued: ワーカーが落ちて 5 分経過（recover_stale）
```

---

## 8. キャッシュとリアルタイム

```mermaid
flowchart LR
    subgraph read["読み取り（Cache-Aside）"]
        Q["GET /products/1"] --> C{"Redis にある？"}
        C -- "ある" --> H["そのまま返す"]
        C -- "ない" --> DB[("DB")] --> SET["Redis に 5 分保存"] --> H
        H --> ET{"If-None-Match が ETag と一致？"}
        ET -- "一致" --> N304["304（ボディなし）"]
        ET -- "違う" --> B200["200 + ETag"]
    end
    subgraph write["更新"]
        U["PATCH 商品"] --> DEL["キャッシュ削除"]
    end
```

```mermaid
flowchart LR
    W["Worker / API（どのサーバーでも）"] -- "PUBLISH user:42" --> R[("Redis")]
    R -- "SUBSCRIBE user:42" --> A1["API サーバー 1"]
    R --> A2["API サーバー 2（ユーザー42 の WebSocket はここ）"]
    A2 -- "WebSocket" --> B["ブラウザ"]
```

---

## 9. ER 図

```mermaid
erDiagram
    users ||--o{ shop_members : ""
    shops ||--o{ shop_members : ""
    shops ||--o{ products : ""
    shops ||--o{ api_keys : ""
    shops ||--o{ coupons : ""
    shops ||--o{ webhook_endpoints : ""
    categories ||--o{ categories : "parent"
    categories ||--o{ products : ""
    products ||--o{ product_variants : ""
    products ||--o{ product_images : ""
    product_variants ||--|| inventory : ""
    product_variants ||--o{ stock_movements : ""
    users ||--o{ cart_items : ""
    product_variants ||--o{ cart_items : ""
    users ||--o{ checkouts : ""
    checkouts ||--o{ orders : "ショップごとに分割"
    checkouts ||--o{ payment_intents : ""
    orders ||--o{ order_items : ""
    orders ||--o{ order_status_history : ""
    orders ||--o| shipments : ""
    orders ||--o{ refunds : ""
    products ||--o{ reviews : ""
    users ||--o{ addresses : ""
    users ||--o{ refresh_tokens : ""
    users ||--o{ user_identities : "OAuth"
    users ||--o{ notifications : ""
    webhook_endpoints ||--o{ webhook_deliveries : ""
```

その他（どこにも紐付かない基盤テーブル）: `outbox_events`, `jobs`, `idempotency_keys`, `payment_events`, `audit_logs`, `feature_flags`。
定義は `backend/app/infra/migrations/*.sql`（コメントで各列の意図を説明）。

---

## 10. ライブラリと用途

### バックエンド

| ライブラリ | 用途 | 主な場所 |
|---|---|---|
| **fastapi** | ルーティング・依存性注入・OpenAPI | `modules/*/router.py`, `api/deps.py` |
| **starlette** | ミドルウェア・WebSocket・静的ファイル（FastAPI の土台） | `middleware/*` |
| **uvicorn** | ASGI サーバー | `Dockerfile` |
| **pydantic / pydantic-settings** | 入出力の検証・設定読み込み | `schemas.py`, `core/config.py` |
| **asyncpg** | PostgreSQL（生 SQL・カーソル・executemany） | `infra/db.py`, `repo.py` |
| **redis** | キャッシュ・レート制限・Pub/Sub・一時データ | `infra/redis.py`, `cache.py`, `rate_limit.py` |
| **PyJWT** | アクセストークン・MFA トークン | `core/security.py` |
| **bcrypt** | パスワードハッシュ | `core/security.py` |
| **pyotp** | 2 段階認証（TOTP） | `modules/auth/service.py` |
| **cryptography** | AES-GCM で秘密値を暗号化 | `core/security.py` |
| **boto3** | S3 / MinIO・署名付き URL | `infra/storage.py` |
| **httpx** | Webhook 送信・OAuth トークン交換 | `infra/http.py` |
| **aiosmtplib** | メール送信 | `infra/mailer.py` |
| **prometheus-client** | メトリクス | `infra/metrics.py`, `main.py` |
| **opentelemetry** | 分散トレーシング | `infra/tracing.py` |
| pytest / pytest-asyncio / httpx-ws | テスト（WebSocket 含む） | `tests/` |
| ruff | Lint（セキュリティルール込み） | `pyproject.toml` |

### フロントエンド

| | 用途 |
|---|---|
| **next** | App Router・ビルド・`/api` の転送 |
| **react** | 画面・状態（useState / Context） |
| **typescript** | API の型チェック（`lib/api.ts`） |
| ブラウザの WebSocket API | リアルタイム通知（`lib/notifications.tsx`） |
