# アーキテクチャ（図で全体像をつかむ）

文字を読む前に、まずこのページの図をざっと眺めてください。
GitHub 上では Mermaid の図がそのまま描画されます。

---

## 1. システム全体

```mermaid
flowchart LR
    B["ブラウザ<br/>(React)"] -- "http://localhost:3000/api/..." --> N["Next.js サーバー<br/>(rewrites で転送)"]
    N -- "http://backend:8000/api/..." --> F["FastAPI<br/>(uvicorn)"]
    F -- "生SQL (asyncpg)" --> P[("PostgreSQL")]
```

| 箱 | 役割 | ポイント |
|---|---|---|
| ブラウザ | 画面表示・入力 | アクセストークンは**メモリ**に保持（localStorage に置かない） |
| Next.js | 画面の配信 ＋ `/api/*` の転送 | ブラウザからは同一オリジンに見える → CORS 不要・Cookie が素直に動く |
| FastAPI | 認証・認可・業務ロジック | ここがこのリポジトリの主役 |
| PostgreSQL | データ保存 | 制約（UNIQUE / CHECK / FK）で最後の砦になる |

---

## 2. バックエンドのレイヤー構成

```mermaid
flowchart TB
    R["routers/ （ルーター層）<br/>HTTP の入口・出口"] --> S["services/ （サービス層）<br/>認可・業務ルール・トランザクション"]
    S --> RP["repositories/ （リポジトリ層）<br/>生SQL だけを書く"]
    RP --> DB[("PostgreSQL")]
    R -. "入力/出力の型" .-> SC["schemas/ (pydantic)"]
    R -. "Depends()" .-> D["api/deps.py<br/>認証ユーザー取得・DB接続・レート制限"]
    S -. "raise AppError" .-> E["core/errors.py"]
    E -. "JSON に変換" .-> H["api/exception_handlers.py"]
```

| 層 | 書くこと | 書かないこと |
|---|---|---|
| routers | パス・クエリ・Cookie の読み書き、ステータスコード | SQL、権限ロジック |
| services | 「誰が何をしてよいか」、処理順序、トランザクション境界 | HTTP（Request/Response）、SQL |
| repositories | SQL | 権限チェック、HTTP |

**なぜ分けるのか**: 「SQL を直したいときは repositories だけ見ればいい」「権限のバグは services を見ればいい」と、変更箇所が予測できるようになるため。

---

## 3. 1 リクエストの一生（ミドルウェアは玉ねぎ構造）

```mermaid
sequenceDiagram
    participant C as クライアント
    participant RC as RequestContext
    participant SH as SecurityHeaders
    participant CO as CORS
    participant TH as TrustedHost
    participant BS as BodySizeLimit
    participant RT as ルーター
    participant DP as Depends（認証など）
    participant SV as サービス
    participant DB as DB

    C->>RC: リクエスト
    RC->>RC: request_id 発行
    RC->>SH: 
    SH->>CO: 
    CO->>TH: Origin 確認
    TH->>BS: Host ヘッダー確認
    BS->>RT: ボディサイズ確認
    RT->>DP: get_conn / get_actor
    DP->>DB: ユーザー確認
    RT->>SV: 処理を依頼
    SV->>DB: SQL
    DB-->>SV: 結果
    SV-->>RT: 結果 or AppError
    RT-->>SH: レスポンス（例外は JSON に変換済み）
    SH-->>RC: セキュリティヘッダー付与
    RC-->>C: X-Request-ID 付与・アクセスログ出力
```

- 実装: `backend/app/main.py` の `create_app()`
- `add_middleware` は **後から追加したものほど外側** になる点に注意。

---

## 4. 認証フロー（ログイン → API 呼び出し → 期限切れ → リフレッシュ）

```mermaid
sequenceDiagram
    participant B as ブラウザ
    participant API as FastAPI
    participant DB as DB

    B->>API: POST /api/auth/login (email, password)
    API->>DB: ユーザー取得・bcrypt で照合
    API->>DB: refresh_tokens に「ハッシュ」を保存
    API-->>B: {access_token}（JSON） + Set-Cookie: refresh_token（httpOnly）

    B->>API: GET /api/projects<br/>Authorization: Bearer access_token
    API->>API: JWT の署名・期限・iss/aud を検証
    API-->>B: 200

    Note over B,API: 15 分後…
    B->>API: GET /api/projects（期限切れトークン）
    API-->>B: 401 AUTH_TOKEN_EXPIRED
    B->>API: POST /api/auth/refresh（Cookie が自動送信）<br/>X-Requested-With: XMLHttpRequest
    API->>DB: 古い refresh を失効 / 新しい refresh を保存（ローテーション）
    API-->>B: {新しい access_token} + Set-Cookie: 新しい refresh_token
    B->>API: GET /api/projects（再試行）
    API-->>B: 200
```

- 実装: `backend/app/services/auth_service.py`、`frontend/lib/api.ts`

### リフレッシュトークンの再利用検知

```mermaid
flowchart LR
    L["ログイン"] --> T1["refresh #1"]
    T1 -- "refresh" --> T2["refresh #2"]
    T2 -- "refresh" --> T3["refresh #3"]
    X["攻撃者が盗んだ #1 を使う"] -.-> T1
    T1 -. "失効済みなのに使われた！" .-> K["family_id が同じ #1〜#3 を<br/>すべて失効 → 401 AUTH_REFRESH_TOKEN_REUSED"]
```

---

## 5. 認可（誰が何をできるか）

```mermaid
flowchart TD
    A["リクエスト"] --> B{"トークンあり？"}
    B -- "なし/不正" --> E401["401"]
    B -- "あり" --> C{"アカウント有効？"}
    C -- "無効" --> E403a["403 AUTH_ACCOUNT_DISABLED"]
    C -- "有効" --> D{"プロジェクトのメンバー？"}
    D -- "いいえ" --> E404["404 PROJECT_NOT_FOUND<br/>(存在を隠す)"]
    D -- "はい" --> F{"操作に必要な役割？<br/>(削除はオーナーのみ 等)"}
    F -- "足りない" --> E403b["403 PROJECT_OWNER_REQUIRED"]
    F -- "OK" --> OK["実行"]
```

| 操作 | admin | オーナー | メンバー | 部外者 |
|---|---|---|---|---|
| ユーザー一覧 `/api/users` | ✅ | ❌ 403 | ❌ 403 | ❌ 403 |
| プロジェクト閲覧 | (メンバーなら) | ✅ | ✅ | ❌ 404 |
| プロジェクト編集・削除・メンバー追加 | (オーナーなら) | ✅ | ❌ 403 | ❌ 404 |
| タスク作成・編集 | | ✅ | ✅ | ❌ 404 |
| タスク削除 | | ✅ | 作成者のみ | ❌ 404 |
| コメント削除 | | ✅ | 投稿者のみ | ❌ 404 |

---

## 6. ER 図（テーブル構造）

```mermaid
erDiagram
    users ||--o{ project_members : "所属"
    projects ||--o{ project_members : "メンバー"
    users ||--o{ projects : "owner"
    projects ||--o{ tasks : "持つ"
    users ||--o{ tasks : "担当(assignee)"
    tasks ||--o{ comments : "持つ"
    users ||--o{ comments : "書く"
    users ||--o{ refresh_tokens : "持つ"
    users ||--o{ audit_logs : "操作"

    users { bigint id PK
        text email "lower(email) で UNIQUE"
        text password_hash
        text role "user/admin"
        bool is_active
        int failed_login_count
        timestamptz locked_until }
    projects { bigint id PK
        text name
        bigint owner_id FK }
    project_members { bigint project_id PK
        bigint user_id PK
        text role "owner/member" }
    tasks { bigint id PK
        bigint project_id FK
        text status "todo/doing/done"
        smallint priority "1-3"
        bigint assignee_id FK
        int version "楽観的ロック" }
    comments { bigint id PK
        bigint task_id FK
        bigint author_id FK }
    refresh_tokens { uuid id PK
        text token_hash "UNIQUE"
        uuid family_id
        timestamptz revoked_at }
    audit_logs { bigint id PK
        text action
        jsonb detail }
```

- 実装: `backend/app/db/migrations/001_init.sql`

---

## 7. 使っているライブラリと用途

### バックエンド（Python）

| ライブラリ | 何に使う？ | 主に出てくる場所 |
|---|---|---|
| **fastapi** | API の定義（ルーティング・依存性注入・OpenAPI 自動生成） | `api/routers/*`, `api/deps.py` |
| **starlette** | FastAPI の土台。ミドルウェア・Request/Response | `middleware/*` |
| **uvicorn** | ASGI サーバー（FastAPI を実際に動かすプロセス） | `Dockerfile` |
| **pydantic** | 入出力の型定義・バリデーション | `schemas/*` |
| **pydantic-settings** | 環境変数を型付き設定に変換 | `core/config.py` |
| **email-validator** | `EmailStr` のメール形式チェック（pydantic[email]） | `schemas/auth.py` |
| **asyncpg** | PostgreSQL への非同期接続・生SQL 実行 | `db/pool.py`, `repositories/*` |
| **PyJWT** | JWT の作成・検証 | `core/security.py` |
| **bcrypt** | パスワードのハッシュ化・照合 | `core/security.py` |
| **python-multipart** | フォーム形式（/login）の受信 | `api/routers/auth.py` |
| pytest / pytest-asyncio / httpx | テスト（非同期・HTTP クライアント） | `tests/*` |

### 標準ライブラリで重要なもの

| モジュール | 用途 |
|---|---|
| `contextvars` | リクエストごとの request_id を保持 |
| `secrets` | 推測不能なリフレッシュトークンを生成 |
| `hashlib` | リフレッシュトークンを SHA-256 でハッシュ化して保存 |
| `logging` | JSON 形式の構造化ログ |

### フロントエンド

| ライブラリ | 用途 |
|---|---|
| **next** | ルーティング（App Router）・ビルド・`/api` の転送（rewrites） |
| **react** | 画面の部品（コンポーネント）と状態管理（useState / useContext） |
| **typescript** | API のレスポンス型をチェック（`lib/api.ts` の型定義） |
