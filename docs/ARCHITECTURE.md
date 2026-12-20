# 設計（アーキテクチャ）

携帯網の監視センターで使われるような「設備の台帳 ＋ 観測 ＋ 障害管理」のしくみを、学習用に小さく作ったものです。
特定の事業者のシステムを再現したものではありません。

---

## 1. 構成

```mermaid
flowchart LR
    subgraph browser[ブラウザ]
        UI[監視コンソール]
    end
    subgraph next[Next.js :3000]
        PAGES[画面<br/>app/*/page.tsx]
        PROXY[/api/* の転送<br/>next.config.ts/]
    end
    subgraph fastapi[FastAPI :8000]
        MW[ミドルウェア]
        CTRL[コントローラー<br/>app/controllers]
        SVC[サービス<br/>app/services]
        REPO[リポジトリ<br/>app/repositories]
    end
    DB[(PostgreSQL<br/>表・ビュー・関数・トリガー)]
    SIM[収集装置・EMS<br/>scripts/simulate.py]

    UI --> PAGES
    UI -- fetch /api/... --> PROXY --> MW
    SIM -- X-API-Key --> MW
    MW --> CTRL --> SVC --> REPO -- 生の SQL --> DB
```

| 使っているもの | 何に使うか |
|---|---|
| **FastAPI** | URL と関数の対応（ルーティング）・依存関係の注入（`Depends`）・入出力の検証・OpenAPI 仕様書の自動生成 |
| **Pydantic** | リクエスト本文・クエリの型チェック（`app/schemas/*.py`）。レスポンスの形も決める（`response_model`） |
| **pydantic-settings** | 環境変数を型付きの設定に変換（`app/core/config.py`）。本番で危ない設定なら起動しない |
| **asyncpg** | PostgreSQL ドライバー。ORM を使わず **生の SQL** を書く（`$1` のプレースホルダーで SQL インジェクションを防ぐ） |
| **PyJWT** | アクセストークン（JWT）の作成・検証（`app/core/security.py`） |
| **bcrypt** | パスワードのハッシュ化（わざと遅い計算で総当たりに強くする） |
| **prometheus-client** | `/metrics` で件数・処理時間を公開（取り込み件数・発報件数など） |
| **httpx** | シミュレーター（API を呼ぶ側）とテスト（API を呼ぶ側を真似る） |
| **pytest / pytest-asyncio** | 本物の PostgreSQL に対するテスト（`backend/tests`） |
| **Next.js / React** | 監視コンソール。グラフは SVG を手書き（`components/charts.tsx`） |

### ディレクトリ

```text
backend/app/
├── main.py              アプリの組み立て（ミドルウェア・コントローラーの登録・ヘルスチェック）
├── dependencies.py      Depends で使う部品（DB 接続・ログイン中の人・権限チェック・レート制限）
│
├── controllers/         ① コントローラー層: HTTP の入口と出口（URL → 関数、ステータス・ヘッダー）
│   ├── node_controller.py      @router.get("/nodes") … などを 1 つずつ書いている
│   ├── alarm_controller.py  …  （機能ごとに 1 ファイル。全 10 ファイル）
│   └── http.py                 ETag / If-Match / Location の部品
├── services/            ② サービス層: 業務のルール・トランザクション・エラーコード
│   ├── node_service.py
│   ├── alarm_engine.py         アラームの発報・集約・根本原因の抑止（このシステムの中心）
│   ├── alarm_service.py …
│   └── audit.py                監査ログを残す
├── repositories/        ③ リポジトリ層: SQL だけ（結果はモデルに詰めて返す）
│   ├── node_repository.py
│   ├── alarm_repository.py …
│   └── sql_builder.py          WHERE 句・UPDATE 文を安全に組み立てる
├── models/              ④ モデル層: DB から取り出したデータの形（dataclass）
│   ├── base.py                 DB の行 → dataclass の変換（Model.from_record）
│   └── node.py, alarm.py …
├── schemas/             ⑤ スキーマ層: API のリクエスト・レスポンスの形（Pydantic）
│   ├── common.py               InputModel（知らない項目を拒否）・ページング・エラーの形
│   └── node.py, alarm.py …
│
├── core/                設定・エラーコード・権限表・パスワード/JWT・ログ・例外 → JSON の変換・カーソル
├── middleware/          request_id・セキュリティヘッダー・サイズ上限
├── db/                  コネクションプール・マイグレーション・SQL ファイル（001〜004）
└── infra/               メトリクス・レート制限
```

### 層の依存の向き

```mermaid
flowchart LR
    CT[controllers] --> SV[services] --> RP[repositories] --> DB[(PostgreSQL)]
    CT --> SC[schemas]
    SV --> SC
    SV --> MD[models]
    RP --> MD
    CT --> MD
```

- 矢印は「使う」向き。逆向き（リポジトリがサービスを呼ぶ、サービスが FastAPI を import する など）はしない
- コントローラーはリポジトリを直接使わない（必ずサービスを通す）
- サービスは入力スキーマ（`NodeIn` など、検証済みの値）を受け取り、モデルを返す。モデル → レスポンスの形への変換は FastAPI が `response_model` で行う

| ファイルの組み合わせ（ノードの例） | 中身 |
|---|---|
| `controllers/node_controller.py` | `GET /nodes` `POST /nodes` `PATCH /nodes/{id}` … と、それぞれのステータス・ヘッダー |
| `services/node_service.py` | 重複・存在しない局舎のエラー、楽観ロックの判定、一括登録の SAVEPOINT |
| `repositories/node_repository.py` / `interface_repository.py` | `SELECT` / `INSERT` / `UPDATE ... WHERE version = $2` |
| `models/node.py` | `Node` `Interface` `NodeDetail`（DB から取り出した形） |
| `schemas/node.py` | `NodeIn` `NodeUpdate` `NodeOut`（API の形・入力チェック） |

---

## 2. ネットワークのモデル

```mermaid
flowchart BT
    subgraph RAN[無線（RAN）]
        RU[RU<br/>無線装置] -- fronthaul --> DU[DU]
        DU -- midhaul --> CU[CU]
        GNB[gNB / eNB<br/>一体型基地局]
    end
    subgraph TRANSPORT[伝送]
        AGR1[収容ルーター AGR01]
        AGR2[収容ルーター AGR02]
        CR1[コアルーター CR01]
        CR2[コアルーター CR02]
    end
    subgraph CORE[コア（5GC / EPC）]
        AMF[AMF] --- SMF[SMF]
        UPF[UPF]
        MME[MME] --- SGW[S-GW]
    end
    CU -- backhaul --> AGR1
    GNB -- backhaul --> AGR1
    GNB -. backhaul（冗長）.-> AGR2
    AGR1 -- aggregation --> CR1
    AGR1 -- aggregation --> CR2
    AGR2 -- aggregation --> CR1
    AGR2 -- aggregation --> CR2
    CR1 === CR2
    CR1 -- bus --> UPF
    CR1 -- bus --> AMF
```

- **リンクの向き**: `a` 端 ＝ 下流（無線側）、`z` 端 ＝ 上流（コア側）。上流をたどるとコアに着く
- **物理リンク**（fronthaul / midhaul / backhaul / aggregation）で「どこが圏外になるか」を計算する
- **論理リンク**（N2 / N3 / N4 / S1 / X2 / Xn）は装置間の制御・データの論理的なつながり。トポロジー図では点線
- **バスリンク**（bus）はコアの装置どうしを局内でつなぐ線
- どの装置どうしをどの種別でつなげるかは表 `link_type_rules` が決める（例: fronthaul は RU → DU だけ）。違反は 422 `LINK_TYPE_NOT_ALLOWED`

### DB が守るルール（アプリのバグがあっても壊れない）

| ルール | しくみ | ファイル |
|---|---|---|
| ホスト名・局舎コードの形式 | `CHECK (hostname ~ '^[A-Z]{3}-…')` | 002_facilities.sql |
| リンクの端のインターフェースは、そのノードのものか | 複合外部キー `(a_interface_id, a_node_id) → interfaces(id, node_id)` | 002 |
| 1 つのインターフェースにリンクは 1 本だけ | トリガー `ensure_interfaces_free` | 002 |
| 局舎がある エリア / ノードがある 局舎 は消せない | `ON DELETE RESTRICT` | 002 |
| 同じ設備・種別の「発生中」アラームは 1 件だけ | 部分ユニークインデックス `WHERE state = 'active'` | 003 |
| 層（core / transport / ran） | 生成列 `GENERATED ALWAYS AS (...)` | 002 |
| 観測データを月ごとの表に分ける | 宣言的パーティション `PARTITION BY RANGE (ts)` | 003 |

---

## 3. アラームの処理

EMS やしきい値判定からアラームが届いたときの流れです（`app/services/alarm_engine.py` の `raise_alarm()`。SQL は `app/repositories/alarm_repository.py`）。

```mermaid
flowchart TD
    IN[アラーム到着<br/>POST /alarms ・ しきい値超過] --> T{種別は正しい?<br/>ノード用/リンク用}
    T -- いいえ --> E422[422 ALARM_TYPE_UNKNOWN /<br/>ALARM_SOURCE_MISMATCH]
    T -- はい --> UP["INSERT ... ON CONFLICT (source_key, alarm_type)<br/>WHERE state = 'active' DO UPDATE"]
    UP --> NEW{新規?<br/>RETURNING xmax = 0}
    NEW -- いいえ --> REP[回数 +1・最終検知を更新<br/>重要度が変われば記録<br/>→ 200]
    NEW -- はい --> MASK["障害マスクに当たるか<br/>matching_mask()"]
    MASK --> RC{上流に根本原因が<br/>出ているか?}
    RC -- はい --> SUP[suppressed_by = 根本原因の ID<br/>（派生として一覧から隠す）]
    RC -- いいえ --> ROOT{自分が根本原因の種別?<br/>NODE_DOWN / POWER_FAILURE / LINK_DOWN}
    ROOT -- はい --> CHILD[下流の発生中アラームを<br/>自分の派生にする]
    ROOT -- いいえ --> OK[独立したアラーム]
    SUP --> R201[201 Created + Location]
    CHILD --> R201
    OK --> R201
```

### 根本原因の判定（冗長構成を考える）

```mermaid
flowchart LR
    subgraph ex1[例1: 冗長なし]
        A1[AGR01 ✕ NODE_DOWN] --- G1[GNB0002<br/>NODE_DOWN]
        G1 -.->|派生として抑止| A1
    end
    subgraph ex2[例2: 冗長あり]
        A2[AGR01 ✕ NODE_DOWN] --- G2[GNB0005<br/>CELL_OUTAGE]
        B2[AGR02 ✓] --- G2
        G2 -.->|別経路で届く<br/>＝独立した障害| X[一覧に出す]
    end
```

1. まず `node_status` ビューで「この装置はコアまで届いているか（`upstream_ok`）」を確認。届いていれば、上流の障害とは無関係
2. 届いていなければ、再帰 CTE で上流をたどり、**一番近い**、**抑止されていない**根本原因アラームを探す
3. 根本原因が復旧したら、派生アラームの抑止を外して**もう一度判定し直す**（別の根本原因がまだ残っていれば、そちらに付け替わる）

### 障害マスク

```mermaid
flowchart LR
    A[アラーム] --> M{マスクに当たる?}
    M -->|範囲: エリア/局舎/ノード/リンク<br/>種別・重要度の条件<br/>期間 tstzrange @> now| Y[記録はするが一覧に出さない<br/>masked = true]
    M -->|当たらない| N[一覧に出す]
```

- リンクのアラームは、両端のノードの局舎・エリアのマスクにも当たる
- **「今マスク中か」は保存せず毎回計算**（`matching_mask(..., now())`）。だから期間が過ぎれば何もしなくても自動で効かなくなる（終了用のバッチ処理が要らない）
- 作成前に `POST /masks/preview` で影響を確認できる。サーバーはトランザクションの中で実際にマスクを作って数え、最後に `ROLLBACK` する

---

## 4. 稼働状態（oper_state）の計算

状態は**保存せず、アラームとトポロジーから毎回計算**します（`004_status_views.sql` のビュー）。
保存すると「アラームは復旧したのに状態は down のまま」のようなズレが起きるためです。

```mermaid
flowchart TD
    S[ノード] --> D{自分に根本原因アラーム?<br/>NODE_DOWN / POWER_FAILURE}
    D -- はい --> DOWN[down 停止]
    D -- いいえ --> U{コアまで届く?<br/>再帰 CTE で到達可能性を計算}
    U -- いいえ --> UNR[unreachable 圏外]
    U -- はい --> M{critical / major の<br/>アラームあり?}
    M -- はい --> DEG[degraded 劣化]
    M -- いいえ --> UP[up 正常]
```

到達可能性の計算（再帰 CTE）:

1. 上流リンクを持たないノード（＝根: コアルーターやコア装置）から出発
2. 切れていないリンクを上流 → 下流にたどって「届くノード」を広げる（`UNION` で重複を除くので、ループしても止まる）
3. 上流リンクが 2 本ある装置は、どちらか 1 本の先が届いていれば `up`

リンクの状態: 自分に LINK_DOWN → `down` ／ 端のノードが停止・圏外 → `impacted` ／ 重いアラーム → `degraded` ／ それ以外 → `up`

---

## 5. 観測データ（トラフィック・KPI）

```mermaid
sequenceDiagram
    participant C as 収集装置
    participant API as POST /telemetry/traffic
    participant DB as traffic_samples（月ごとのパーティション）
    participant ENG as アラームエンジン
    C->>API: 最大 5000 件をまとめて送る
    API->>API: 存在しないリンクの行は rejected に入れて除外<br/>同じ (リンク, 時刻) がバッチ内に重複していたら後勝ち
    API->>DB: UNNEST で配列を表に展開 → 1 回の INSERT<br/>ON CONFLICT DO UPDATE（再送しても重複しない）
    API->>ENG: リンクごとの最新値でしきい値判定
    Note over ENG: 使用率 ≥ 警告値 → major / ≥ 重大値 → critical<br/>警告値の 90% 未満 → 自動復旧（ヒステリシス）
    API-->>C: 200 {accepted, inserted, updated, rejected, alarms_raised, alarms_cleared}
```

- **パーティション**: `traffic_samples` は月ごとの子テーブルに分かれている。期間を指定した検索は該当する月だけを読む。古い月は表ごと削除できる（行を 1 件ずつ消すより桁違いに速い）
- **集計**: `date_bin('5 minutes', ts, ...)` で時刻を箱に丸めて `GROUP BY`。`percentile_cont(0.95)` で 95 パーセンタイル（瞬間的なピークを除いた実質の最大値。回線増強の判断に使われる）
- **ヒステリシス**: 発報と同じ値で復旧すると、値が境目を行き来するたびに発報・復旧を繰り返す（フラッピング）。復旧の基準を少し下げて防ぐ

---

## 6. 認証と権限

```mermaid
flowchart LR
    REQ[リクエスト] --> H{ヘッダー}
    H -->|X-API-Key: nk_接頭辞_秘密| K[接頭辞で行を探す →<br/>SHA-256 を定数時間比較<br/>→ scopes]
    H -->|Authorization: Bearer JWT| J[署名・期限・発行者・<br/>対象を検証 → DB で有効か確認<br/>→ role の権限]
    H -->|どちらもない| E401[401]
    K --> P{必要な権限を持つ?}
    J --> P
    P -- いいえ --> E403[403 + 必要な権限名]
    P -- はい --> OK[処理へ]
```

| 権限 | viewer | operator | engineer | admin | API キーに付与 |
|---|:-:|:-:|:-:|:-:|:-:|
| read（参照） | ✓ | ✓ | ✓ | ✓ | ✓ |
| alarm:operate（確認・復旧・コメント） | | ✓ | ✓ | ✓ | |
| mask:write（障害マスク） | | ✓ | ✓ | ✓ | |
| facility:write（設備の登録・変更） | | | ✓ | ✓ | |
| threshold:write / user:manage | | | | ✓ | |
| telemetry:ingest / alarm:ingest | | | | | ✓ |

- 画面は `can("mask:write")` のように**権限名**でボタンを出し分ける（ロール名で分岐しない）。ただしこれは使いやすさのため。本当の防御はサーバー側の 403
- 権限の表は `app/core/permissions.py` の 1 か所だけにある

---

## 7. データの関係（主な表）

```mermaid
erDiagram
    areas ||--o{ sites : "持つ"
    sites ||--o{ nodes : "設置"
    nodes ||--o{ interfaces : "持つ"
    interfaces ||--o| links : "a端 / z端"
    links ||--o{ traffic_samples : "観測"
    nodes ||--o{ node_kpi_samples : "観測"
    nodes ||--o{ alarms : "発生"
    links ||--o{ alarms : "発生"
    alarms ||--o{ alarm_events : "履歴"
    alarms ||--o{ alarms : "suppressed_by（派生）"
    masks }o--o{ alarms : "期間・範囲で一致"
    users ||--o{ refresh_tokens : "持つ"
    users ||--o{ api_keys : "発行"
    users ||--o{ audit_logs : "操作"
```

- `alarms.source_key` は生成列（`'node:12'` / `'link:5'`）。ノードとリンクのアラームを同じ一意制約で扱うため
- `alarm_events` は追記だけ（誰が・いつ・何をしたか）。アラーム本体の行を書き換えても履歴は残る
- `audit_logs` は設定・設備の変更の記録（誰が・どの IP から・どの request_id で）

---

## 8. 本番で考えること（このリポジトリでは簡略化しているもの）

| 項目 | このリポジトリ | 本番 |
|---|---|---|
| レート制限 | プロセス内のメモリ（`app/infra/rate_limit.py`） | Redis などで全サーバー共通に |
| 古いパーティションの削除 | 手動 | 定期ジョブで `DROP TABLE traffic_samples_2026_01` |
| アラームの通知 | 画面のポーリング（15 秒） | WebSocket / メール / チャット通知 |
| HTTPS | なし | ロードバランサーで終端し、`COOKIE_SECURE=true`（設定しないと本番では起動しない） |
| 観測データの量 | 数万行 | 数十億行 → 時系列 DB や集計済みテーブルを併用 |
