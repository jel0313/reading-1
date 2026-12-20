# リクエスト → レスポンスの流れ

このシステムの基本は「**HTTP リクエストを受けて、処理して、HTTP レスポンスを返す**」の繰り返しです。
ここでは 1 本のリクエストが、どのファイルを、どの順番で通るかを追います。

> この文書の HTTP のやり取りは、実際に API を動かして記録したものです（トークンなどは一部省略）。

---

## 1. 全体像: 誰が誰にリクエストを送るか

```mermaid
flowchart LR
    subgraph clients[クライアント（リクエストを送る側）]
        UI[監視コンソール<br/>Next.js]
        SIM[収集装置・EMS<br/>scripts/simulate.py]
        CURL[curl / Swagger UI]
    end
    subgraph server[サーバー（レスポンスを返す側）]
        API[FastAPI<br/>backend/app]
        DB[(PostgreSQL)]
    end
    UI -- "Bearer トークン（人）" --> API
    SIM -- "X-API-Key（機械）" --> API
    CURL --> API
    API -- "生の SQL（asyncpg）" --> DB
```

| 送る側 | 認証 | 主に呼ぶ API | 例 |
|---|---|---|---|
| 監視コンソール（人） | ログインして得た JWT を `Authorization: Bearer ...` | 参照・アラーム操作・設備登録 | オペレーターがアラームを確認する |
| 収集装置・EMS（機械） | 管理画面で発行した API キーを `X-API-Key: nk_...` | 観測データ・アラームの送信 | 1 分ごとに全リンクのトラフィックを送る |

---

## 2. 1 本のリクエストが通る道のり

例: エンジニアがノードの版数を更新する `PATCH /api/v1/nodes/22`

```mermaid
sequenceDiagram
    autonumber
    participant C as クライアント
    participant MW as ミドルウェア<br/>app/middleware/*
    participant DEP as 依存関係<br/>app/dependencies.py
    participant CT as コントローラー<br/>node_controller.py
    participant SV as サービス<br/>node_service.py
    participant RP as リポジトリ<br/>node_repository.py
    participant DB as PostgreSQL

    C->>MW: PATCH /api/v1/nodes/22<br/>Authorization / If-Match / JSON 本文
    Note over MW: request_id を採番・サイズ上限・<br/>Host 検証・CORS
    MW->>DEP: 
    Note over DEP: ① JWT を検証して「誰か」を特定（auth_service）<br/>② 権限（facility:write）を確認<br/>③ DB 接続を 1 本借りる
    DEP->>CT: actor, conn
    Note over CT: ④ 本文をスキーマ（NodeUpdate）で検証<br/>⑤ If-Match ヘッダーを読む
    CT->>SV: update_node(conn, actor, 22, version=1, data)
    Note over SV: ⑥ トランザクション開始
    SV->>RP: update_if_version(conn, 22, 1, 変更する項目)
    RP->>DB: UPDATE nodes SET ... WHERE id=$1 AND version=$2
    DB-->>RP: UPDATE 1（0 なら版が古い）
    RP-->>SV: True / False
    Note over SV: False なら AppError(PRECONDITION_FAILED)<br/>True なら監査ログを残してコミット
    SV->>RP: find_by_id(conn, 22)
    RP->>DB: SELECT ... FROM nodes JOIN ...
    DB-->>RP: 行
    RP-->>SV: モデル Node（dataclass）
    SV-->>CT: モデル NodeDetail
    Note over CT: ⑦ ETag: "v2" を付ける<br/>⑧ response_model（スキーマ）の形に変換
    CT-->>MW: 200 + JSON + ETag: "v2"
    Note over MW: セキュリティヘッダー付与・<br/>アクセスログ・メトリクス記録
    MW-->>C: HTTP/1.1 200 OK
```

### 層の役割

```mermaid
flowchart TB
    subgraph CT["コントローラー  app/controllers/*_controller.py"]
        c1["URL → 関数（@router.patch）"] --> c2["パス・クエリ・ヘッダー・本文を受け取る"] --> c3["サービスを呼ぶ"] --> c4["ステータス・ヘッダーを決めて返す"]
    end
    subgraph SV["サービス  app/services/*_service.py"]
        s1["業務のルールで判断<br/>（ダメなら AppError）"] --- s2["トランザクションの範囲を決める"] --- s3["監査ログを残す"]
    end
    subgraph RP["リポジトリ  app/repositories/*_repository.py"]
        r1["SQL を実行"] --> r2["結果をモデルに詰めて返す"]
    end
    SC["スキーマ  app/schemas<br/>API の入出力の形（Pydantic）"] -.使う.- CT
    MD["モデル  app/models<br/>DB から取り出したデータの形（dataclass）"] -.使う.- SV
    MD -.使う.- RP
    CT --> SV --> RP
```

| 層 | 知っていること | 知らないこと（書いてはいけないこと） |
|---|---|---|
| コントローラー | HTTP（URL・ステータス・ヘッダー）、スキーマ | SQL、業務のルール、リポジトリ |
| サービス | 業務のルール、トランザクション、エラーコード | HTTP（FastAPI）、SQL の書き方 |
| リポジトリ | SQL、テーブル・列の名前 | エラーコード、HTTP。見つからなければ None を返すだけ |
| モデル | DB から取り出したデータの形 | 他の層 |
| スキーマ | API の入出力の形・入力チェック | DB |

こう分けると、たとえば「SQL を変えたい」ときはリポジトリだけ、「エラーの条件を変えたい」ときはサービスだけを読めばよくなります。

### URL から、処理するコードを探す

```mermaid
flowchart LR
    REQ["PATCH /api/v1/nodes/22"] --> MAIN["app/main.py<br/>app.include_router(node_router, prefix='/api/v1')"]
    MAIN --> CTRL["controllers/node_controller.py<br/>@router.patch('/nodes/{node_id}')<br/>update_node()"]
    CTRL --> SVC["services/node_service.py<br/>update_node()"]
    SVC --> REPO["repositories/node_repository.py<br/>update_if_version()"]
```

1. `app/main.py` の `create_app()` で、機能ごとのルーターを `app.include_router(...)` で 1 つずつ登録している（コメントにそのルーターが受け持つ URL とファイルを書いてある）
2. 各コントローラーの中では、`@router.get(...)` / `@router.patch(...)` のように **1 つの URL に 1 つの関数**を書いている
3. 全 URL と処理する関数の対応表は [API_ENDPOINTS.md](API_ENDPOINTS.md)

### 各段の役割

| 段 | ファイル | やること | 失敗したら |
|---|---|---|---|
| ミドルウェア | `app/middleware/request_context.py` | request_id を付ける・アクセスログ・処理時間の計測 | — |
| | `app/middleware/body_size.py` | 本文が大きすぎたら中身を読まずに断る | 413 `REQUEST_TOO_LARGE` |
| | `app/middleware/security_headers.py` | `X-Content-Type-Options` などをすべての応答に付ける | — |
| | FastAPI 標準 `TrustedHostMiddleware` / `CORSMiddleware` | 知らないホスト名・他サイトからの呼び出しを断る | 400 / CORS エラー |
| 依存関係 | `app/dependencies.py` `get_actor()` → `app/services/auth_service.py` | トークン・API キーを検証して「誰か」を決める | 401 `AUTH_*` |
| | `app/dependencies.py` `require(perm)` | 権限を確認する | 403 `PERMISSION_DENIED` |
| | `app/db/pool.py` `get_conn()` | コネクションプールから DB 接続を借り、終わったら返す | 503 |
| 入力検証 | `app/schemas/*.py`（Pydantic） | 型・形式・範囲をチェック。知らない項目は拒否（`extra="forbid"`） | 422 `VALIDATION_ERROR` |
| コントローラー | `app/controllers/*_controller.py` | URL と関数の対応。HTTP の約束ごと（ステータス・ヘッダー）を担当 | — |
| サービス | `app/services/*_service.py` | 業務ルール・トランザクション | 404 / 409 / 412 / 422 |
| リポジトリ | `app/repositories/*_repository.py` | SQL（結果はモデルに詰める） | （制約違反はサービスが翻訳） |
| 例外の変換 | `app/core/exception_handlers.py` | すべての例外を同じ形のエラー JSON に変換 | 500 `INTERNAL_ERROR`（詳細はログだけ） |

> ミドルウェアは「玉ねぎの皮」のように重なっていて、リクエストは外 → 内、レスポンスは内 → 外の順に通ります。
> 登録順は `app/main.py` の `create_app()` を見てください（後から `add_middleware` したものが外側）。

---

## 3. 実際のやり取り

### 3-1. ログイン → トークン

```http
POST /api/v1/auth/login
Content-Type: application/x-www-form-urlencoded

username=engineer@example.com&password=********
```

```http
HTTP/1.1 200 OK
set-cookie: refresh_token=…; HttpOnly; Max-Age=604800; Path=/api/v1/auth; SameSite=strict

{"access_token":"eyJhbGciOiJ…","token_type":"bearer","expires_in":900}
```

- **アクセストークン**（15 分）は JSON で返し、画面はメモリに持つ
- **リフレッシュトークン**（7 日）は `HttpOnly` Cookie。JavaScript から読めないので、XSS で盗まれにくい
- 期限が切れたら `POST /auth/refresh` で新しいペアに交換（使った古いリフレッシュトークンは無効になる。もう一度使われたら盗難とみなしてその系統をすべて無効化）

トークンなしで呼ぶと:

```http
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer

{"error":{"code":"AUTH_NOT_AUTHENTICATED","message":"ログインが必要です。","request_id":"4026267f..."}}
```

### 3-2. 条件付き GET（ETag / 304）

```http
GET /api/v1/nodes/22
Authorization: Bearer eyJ…
```
```http
HTTP/1.1 200 OK
etag: "v1"
x-request-id: ae2e8a90...
```

2 回目に `If-None-Match` を付けると、変わっていなければ **本文なし** で返る（通信量の節約）:

```http
GET /api/v1/nodes/22
If-None-Match: "v1"
```
```http
HTTP/1.1 304 Not Modified
etag: "v1"
```

### 3-3. 楽観ロック（If-Match / 428 / 412）

2 人が同じノードを同時に編集しても、**後から保存した人が前の人の変更を黙って上書きしない**ための仕組みです。

```mermaid
sequenceDiagram
    participant A as Aさん
    participant B as Bさん
    participant API as API
    A->>API: GET /nodes/22
    API-->>A: 200 ETag: "v1"
    B->>API: GET /nodes/22
    API-->>B: 200 ETag: "v1"
    A->>API: PATCH If-Match: "v1"
    API-->>A: 200 ETag: "v2"（成功）
    B->>API: PATCH If-Match: "v1"
    API-->>B: 412 PRECONDITION_FAILED<br/>details: current_etag "v2"
    Note over B: 画面: 「他の人が先に更新しました」<br/>→ 読み直してからやり直す
```

```http
PATCH /api/v1/nodes/22                       ← If-Match を付け忘れた
HTTP/1.1 428 Precondition Required
{"error":{"code":"PRECONDITION_REQUIRED","message":"更新には If-Match ヘッダー（取得時の ETag）が必要です。", ...}}

PATCH /api/v1/nodes/22   If-Match: "v1"      ← 最新
HTTP/1.1 200 OK
etag: "v2"

PATCH /api/v1/nodes/22   If-Match: "v1"      ← もう古い
HTTP/1.1 412 Precondition Failed
{"error":{"code":"PRECONDITION_FAILED","message":"他の人が先に更新しています。最新の内容を取得し直してください。",
          "details":[{"current_etag":"\"v2\""}], ...}}
```

リポジトリの SQL は `UPDATE ... WHERE id = $1 AND version = $2` の 1 文だけ（`app/repositories/node_repository.py` `update_if_version()`）。0 行更新なら「版が古い」と判定します（`SELECT` してから `UPDATE` する 2 段階だと、その間に割り込まれる）。

### 3-4. 入力エラー（422）と業務ルールのエラー

形式の誤り（Pydantic が検出）。**項目ごとに理由**が返るので、画面は該当欄の横に表示できます:

```json
{"error":{"code":"VALIDATION_ERROR","message":"入力内容に誤りがあります。","details":[
  {"location":"body","field":"hostname","type":"string_pattern_mismatch","message":"String should match pattern '^[A-Z]{3}-[A-Z]{2,5}[0-9]{2,4}$'"},
  {"location":"body","field":"mgmt_ip","type":"ip_any_address","message":"value is not a valid IPv4 or IPv6 address"}]}}
```

形式は正しいが、業務ルールに反する（サービス層が検出）:

```json
{"error":{"code":"LINK_TYPE_NOT_ALLOWED","message":"このリンク種別では、指定したノード種別どうしをつなげません。",
  "details":[{"link_type":"fronthaul","given":"amf → smf","allowed_a":["ru"],"allowed_z":["du"]}]}}
```

権限がない（誰かは分かっている）:

```json
{"error":{"code":"PERMISSION_DENIED","message":"この操作を行う権限がありません。",
  "details":[{"required_permission":"facility:write","your_role":"viewer"}]}}
```

今の状態と衝突する（409）:

```json
{"error":{"code":"NODE_HAS_LINKS","message":"リンクがつながっているノードは削除できません。先にリンクを削除してください。"}}
```

### 3-5. アラームの発報（201 と 200 の使い分け）

EMS が障害を通知します。**同じ設備・同じ種別のアラームが発生中なら、新しい行を作らずに回数を数える**（集約）ので、ステータスで区別できます。

```http
POST /api/v1/alarms
X-API-Key: nk_devsim01_…
Content-Type: application/json

{"hostname":"TKY-AGR01","alarm_type":"NODE_DOWN","message":"監視応答なし"}
```
```http
HTTP/1.1 201 Created                         ← 新しいアラーム
location: /api/v1/alarms/8

{"id":8,"source_name":"TKY-AGR01","alarm_type":"NODE_DOWN","severity":"critical","state":"active",
 "occurrence_count":1,"suppressed_by":null,"masked":false, ...}
```

同じ通知がもう一度来ると:

```http
HTTP/1.1 200 OK                              ← 既存のアラームに集約（"occurrence_count":2）
```

その配下の装置（TKY-GNB0002）からもアラームが来ると、**根本原因（#8）の派生**として抑止されます。
一方、2 本の上りを持つ TKY-GNB0005 は別経路で生きているので抑止されません:

```text
TKY-GNB0002 NODE_DOWN   → "suppressed_by": 8     （AGR01 が落ちたせい。一覧に出さない）
TKY-GNB0005 CELL_OUTAGE → "suppressed_by": null  （冗長経路あり＝独立した障害。一覧に出す）
```

### 3-6. 観測データの取り込み（まとめて送る）

```http
POST /api/v1/telemetry/traffic
X-API-Key: nk_devsim01_…

{"samples":[
  {"link_name":"TKY-GNB0002:xe-0/0/0--TKY-AGR01:xe-0/0/3","ts":"2026-12-20T15:06:00Z","in_bps":9600000000,"out_bps":2100000000},
  {"link_id":9999,"ts":"2026-12-20T15:06:00Z","in_bps":1,"out_bps":1}
]}
```
```http
HTTP/1.1 200 OK

{"accepted":1,"inserted":0,"updated":1,
 "rejected":[{"index":1,"code":"LINK_NOT_FOUND","link_id":9999,"link_name":null}],
 "alarms_raised":[12],"alarms_cleared":[]}
```

（`"updated":1` は、同じリンク・同じ時刻のデータがすでにあったので上書きした、という意味。）

- 1 件ずつ送ると HTTP の往復だけで時間がかかるので、**最大 5000 件をまとめて**送る
- 存在しないリンクの行だけ断り、残りは受け付ける（**部分的な失敗を行ごとに返す**）
- 同じ `(リンク, 時刻)` を再送しても重複しない（`ON CONFLICT DO UPDATE`）→ 収集装置は「タイムアウトしたら再送」してよい（**冪等**）
- その場でしきい値を判定。10 Gbps の回線に 9.6 Gbps ＝ 96% なので、重大アラーム #12 を自動発報

---

## 4. HTTP メソッドとステータスの使い分け（このシステムのルール）

```mermaid
flowchart TD
    Q{何をする?} -->|読む| GET[GET<br/>200 / 304 / 404]
    Q -->|作る| POST[POST<br/>201 + Location]
    Q -->|一部を変える| PATCH[PATCH + If-Match<br/>200 / 412 / 428]
    Q -->|丸ごと置き換える| PUT[PUT<br/>しきい値の設定]
    Q -->|消す| DELETE[DELETE<br/>204 / 409]
    Q -->|動詞的な操作| ACT[POST /alarms/1/ack<br/>POST /masks/1/cancel]
    Q -->|まとめて| BULK[POST /nodes/bulk<br/>201 全部成功 / 207 一部成功]
```

すべてのステータスとエラーコードの一覧は [ERROR_CODES.md](ERROR_CODES.md)、エンドポイントと処理する関数の対応は [API_ENDPOINTS.md](API_ENDPOINTS.md) にあります（どちらもコードから自動生成）。

---

## 5. 自分で試す

```bash
# ログインしてトークンを変数に入れる
TOKEN=$(curl -s -X POST localhost:8000/api/v1/auth/login \
  -d 'username=operator@example.com&password=Password123' | python3 -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# ヘッダーも見たいときは -i
curl -i localhost:8000/api/v1/alarms -H "Authorization: Bearer $TOKEN"

# 機械として（API キーで）アラームを送る
curl -i -X POST localhost:8000/api/v1/alarms \
  -H "X-API-Key: nk_devsim01_local-development-only-simulator-key" \
  -H "Content-Type: application/json" \
  -d '{"hostname":"TKY-CR01","alarm_type":"FAN_FAILURE","message":"テスト"}'
```

ブラウザなら http://localhost:8000/docs（Swagger UI）の「Authorize」にメールアドレスとパスワードを入れると、ログインした状態で画面から試せます（`OAuth2PasswordBearer` を使っているため）。
シミュレーター（`python -m scripts.simulate --verbose`）を動かすと、送った本文と返ってきた本文が 1 往復ずつ表示されます。
