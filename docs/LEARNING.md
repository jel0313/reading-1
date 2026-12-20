# 学ぶことリスト

コードを読みながらチェックを入れていく一覧です。各項目に「どのファイルを読めばよいか」を付けています。
パスは `backend/` `frontend/` からの相対パスです。

## 読む順番（おすすめ）

```mermaid
flowchart LR
    A["① 1 本のリクエストを追う<br/>docs/REQUEST_RESPONSE.md"] --> B["② 入口<br/>app/main.py"]
    B --> C["③ 単純な CRUD<br/>controllers/facility_controller.py"]
    C --> D["④ 層の流れ<br/>node_controller → node_service<br/>→ node_repository → models/node"]
    D --> E["⑤ 認証・権限<br/>dependencies.py<br/>services/auth_service.py"]
    E --> F["⑥ 業務の中心<br/>services/alarm_engine.py"]
    F --> G["⑦ SQL の応用<br/>db/migrations/*.sql<br/>repositories/topology_repository.py"]
    G --> H["⑧ テストで動きを確かめる<br/>tests/"]
    H --> I["⑨ 画面側<br/>frontend/lib/api.ts"]
```

各段階で、そのファイルのテスト（`backend/tests/`）も一緒に読むと「何を保証しているか」が分かります。

---

## 0. 層の分け方（このリポジトリの構成）

```mermaid
flowchart LR
    REQ[HTTP リクエスト] --> CT["コントローラー<br/>app/controllers"]
    CT -- "入力スキーマ" --> SV["サービス<br/>app/services"]
    SV --> RP["リポジトリ<br/>app/repositories"]
    RP -- 生の SQL --> DB[(PostgreSQL)]
    DB -- 行 --> RP
    RP -- "モデル（dataclass）" --> SV
    SV -- モデル --> CT
    CT -- "出力スキーマの形" --> RES[HTTP レスポンス]
```

- [ ] 層ごとの役割と「やってはいけないこと」 — `app/controllers/__init__.py` ほか各層の `__init__.py`
- [ ] コントローラーは HTTP だけ（ステータス・ヘッダー・スキーマ）。SQL もリポジトリも直接使わない — `app/controllers/node_controller.py`
- [ ] サービスは業務のルールとトランザクション。HTTP（FastAPI）を知らない — `app/services/node_service.py`
- [ ] リポジトリは SQL だけ。エラーコードを投げず、見つからなければ None を返す — `app/repositories/node_repository.py`
- [ ] モデル（DB から取り出したデータの形）とスキーマ（API の入出力の形）を分ける。例: `Alarm.sev_rank` はモデルにだけある — `app/models/alarm.py`, `app/schemas/alarm.py`
- [ ] DB の行 → dataclass の変換を 1 か所に（`Model.from_record()`） — `app/models/base.py`
- [ ] 依存関係（Depends）は薄く。中身の確認はサービスに任せる — `app/dependencies.py`

## 1. Web システムの基本

- [ ] HTTP のリクエスト（メソッド・URL・ヘッダー・本文）とレスポンス（ステータス・ヘッダー・本文） — `docs/REQUEST_RESPONSE.md`
- [ ] REST の考え方: 名詞の URL（`/nodes/22`）＋ 動詞のメソッド（GET / POST / PATCH / DELETE） — `docs/API_ENDPOINTS.md`
- [ ] 動詞的な操作の表し方（`POST /alarms/8/ack`、`POST /masks/3/cancel`） — `app/controllers/alarm_controller.py`
- [ ] ステータスコードの使い分け（200 / 201 / 204 / 207 / 304 / 400 / 401 / 403 / 404 / 409 / 412 / 422 / 428 / 429） — `docs/ERROR_CODES.md`
- [ ] `Location` ヘッダー（作ったものの URL を返す） — `app/controllers/http.py` `created()`
- [ ] 一覧の全件数を `X-Total-Count` ヘッダーで返す — `app/controllers/node_controller.py`
- [ ] CSV のダウンロード（`Content-Type: text/csv`・`Content-Disposition`・Excel 用の BOM） — `app/controllers/alarm_controller.py` `export_csv()`
- [ ] 人（ブラウザ）と機械（収集装置）で認証方法を分ける — `app/dependencies.py`, `app/services/auth_service.py`
- [ ] 同じオリジンへのプロキシで CORS を不要にする — `frontend/next.config.ts`

## 2. FastAPI

- [ ] アプリの組み立て（ルーター登録・ミドルウェア・例外ハンドラー） — `app/main.py`
- [ ] `lifespan`（起動時に DB 接続プールを作り、終了時に閉じる） — `app/main.py`
- [ ] `APIRouter` と `include_router(..., prefix="/api/v1")` で機能ごとのルーターを 1 つずつ登録する（URL → どのファイルのコントローラーか） — `app/main.py` `create_app()`
- [ ] パスパラメーター・クエリパラメーターの型と制約（`Annotated[int, Path(ge=1)]`、`Query(max_length=…)`） — `app/controllers/node_controller.py`
- [ ] `Literal` で許可する値を限定（`sort: Literal["name", "-utilization"]`） — `app/schemas/link.py`
- [ ] `Depends` による依存関係の注入（DB 接続・ログイン中の人） — `app/dependencies.py`
- [ ] 依存関係を作る関数（`require("mask:write")` のように引数を取る） — `app/dependencies.py` `require()`
- [ ] クラスを依存関係にして、たくさんのクエリ条件をまとめる — `app/controllers/alarm_controller.py` `AlarmQuery`
- [ ] `response_model` で返す形を決める（余計な列を返さない） — 各 `app/controllers/*_controller.py`
- [ ] ヘッダーの読み取り（`If-Match`・`X-API-Key`） — `app/controllers/http.py`, `app/dependencies.py`
- [ ] フォーム形式の受信（`OAuth2PasswordRequestForm`） — `app/controllers/auth_controller.py`
- [ ] `Response` を引数に取ってヘッダーやステータスを変える — `app/controllers/http.py`
- [ ] `StreamingResponse`（大きなデータを少しずつ返す） — `app/controllers/alarm_controller.py`
- [ ] OpenAPI（`/docs`）が型定義から自動で作られること。本番では非公開にする — `app/main.py`

## 3. 入力の検証（Pydantic）

- [ ] `BaseModel` と `Field`（`min_length`・`ge`・`pattern`） — `app/schemas/node.py`
- [ ] 知らない項目を拒否する（`extra="forbid"`。`id` や `version` を送り込まれない＝マスアサインメント対策） — `app/schemas/common.py` `InputModel`
- [ ] 特別な型（`IPvAnyAddress`・`EmailStr`・タイムゾーン付き `datetime`） — `app/schemas/node.py`, `app/schemas/mask.py`
- [ ] 複数項目にまたがるチェック（`@model_validator`。例: 「ID か名前のどちらか一方」「終了は開始より後」） — `app/schemas/alarm.py` `SourceIn`
- [ ] 検証エラーを「項目ごとの理由」に変換して返す — `app/core/exception_handlers.py`
- [ ] 環境変数を型付きの設定にする（`pydantic-settings`）。本番で危ない設定なら起動させない — `app/core/config.py`

## 4. CRUD と生の SQL（asyncpg）

- [ ] コネクションプール（毎回接続を作らずに使い回す）と、リクエストごとの貸し出し・返却 — `app/db/pool.py`
- [ ] プレースホルダー `$1, $2`（文字列連結で SQL を作らない＝SQL インジェクション対策） — すべての SQL
- [ ] 部分更新の SQL を安全に組み立てる（列名は許可リストからだけ） — `app/repositories/sql_builder.py` `build_update_set()`
- [ ] 条件の組み立て（`Where` クラス） — `app/repositories/sql_builder.py`
- [ ] `RETURNING`（INSERT / UPDATE した結果をそのまま返す） — `app/repositories/node_repository.py`
- [ ] トランザクション（全部成功か、全部取り消しか） — `app/services/node_service.py`
- [ ] SAVEPOINT（一括登録で 1 件だけ失敗しても他は残す） — `app/services/node_service.py` `bulk_create()`
- [ ] 制約違反（一意・外部キー）を、制約名でエラーコードに変換 — `app/services/node_service.py` `translate_db_error()`
- [ ] 楽観ロック（`WHERE id = $1 AND version = $2` が 0 行なら他の人が先に更新した） — `app/repositories/node_repository.py`
- [ ] オフセット方式のページング（ページ番号で飛べる。データが増えると遅い・ずれる） — `app/repositories/node_repository.py` `list_page()`
- [ ] カーソル方式のページング（`(重要度, 時刻, id) < (…)`。速くてずれない） — `app/services/alarm_service.py` `list_alarms()`, `app/core/pagination.py`
- [ ] マイグレーション（SQL ファイルを順番に 1 回だけ流す。適用済みを表に記録） — `app/db/migrate.py`

## 5. SQL の応用（PostgreSQL）

- [ ] CHECK 制約・正規表現での形式チェック — `db/migrations/002_facilities.sql`
- [ ] 複合外部キー（「このインターフェースは本当にこのノードのものか」を DB が保証） — `002_facilities.sql`
- [ ] トリガー（1 つのインターフェースにリンクは 1 本だけ） — `002_facilities.sql` `ensure_interfaces_free`
- [ ] 生成列（`layer` を `node_type` から自動計算・`source_key`） — `002`, `003`
- [ ] `inet` 型と CIDR 検索（`mgmt_ip <<= '10.0.0.0/24'`） — `app/repositories/node_repository.py`
- [ ] `jsonb`（装置ごとに違う属性） — `002_facilities.sql`
- [ ] 部分ユニークインデックス（「発生中」のアラームだけ一意） — `003_monitoring.sql`
- [ ] UPSERT（`INSERT ... ON CONFLICT DO UPDATE`）で集約・冪等な取り込み — `app/repositories/alarm_repository.py` `upsert_active()`, `app/repositories/telemetry_repository.py`
- [ ] `RETURNING (xmax = 0)` で「新規か更新か」を判定（パーティション表では使えないので別の方法） — `app/repositories/alarm_repository.py` / `app/repositories/telemetry_repository.py` のコメント
- [ ] `UNNEST` で配列を表に展開して一括 INSERT — `app/repositories/telemetry_repository.py`
- [ ] `COPY` で大量データを高速投入 — `scripts/seed.py`
- [ ] 宣言的パーティション（月ごとの表） — `003_monitoring.sql`
- [ ] 範囲型 `tstzrange` と `@>`（期間に今が含まれるか）・GiST インデックス — `003_monitoring.sql` `masks`
- [ ] SQL 関数（`matching_mask()`） — `003_monitoring.sql`
- [ ] ビュー（状態を保存せずに毎回計算） — `004_status_views.sql`
- [ ] 再帰 CTE（上流をたどる・到達可能性・`CYCLE` 句でループ防止） — `004_status_views.sql`, `app/repositories/topology_repository.py`
- [ ] 幅優先探索で最短経路（配列に通ったノードを貯める） — `app/repositories/topology_repository.py` `shortest_path()`
- [ ] `LATERAL`（各リンクの最新サンプルを 1 件ずつ取る） — `app/repositories/link_repository.py`
- [ ] 時系列の集計（`date_bin`・`percentile_cont`・`generate_series` で 0 件の時間帯も出す） — `app/repositories/telemetry_repository.py`, `app/repositories/dashboard_repository.py`
- [ ] `FILTER (WHERE …)` で 1 回の集計から複数の件数 — `app/repositories/dashboard_repository.py`
- [ ] トランザクションを ROLLBACK する「お試し実行」 — `app/services/mask_service.py` `preview()`

## 6. 認証・認可

- [ ] パスワードは bcrypt でハッシュ化して保存（元に戻せない・わざと遅い） — `app/core/security.py`
- [ ] 存在しないユーザーでも同じ時間をかける（ユーザーの有無を推測させない） — `app/services/auth_service.py` `dummy_verify`
- [ ] ログイン失敗の回数でアカウントをロック（423 + `Retry-After`） — `app/services/auth_service.py`
- [ ] JWT（署名・有効期限・発行者・対象の検証） — `app/core/security.py`
- [ ] JWT の中の権限を信じず、毎回 DB で有効か確認（無効化を即時反映） — `app/services/auth_service.py` `authenticate_access_token()`
- [ ] アクセストークン（短命・メモリ）とリフレッシュトークン（長命・HttpOnly Cookie）の使い分け — `app/controllers/auth_controller.py`, `frontend/lib/api.ts`
- [ ] リフレッシュトークンの使い捨て（ローテーション）と、再利用の検知（盗難とみなして系統ごと無効化） — `app/services/auth_service.py` `refresh()`
- [ ] CSRF 対策（Cookie を使う API にカスタムヘッダーを必須にする） — `app/dependencies.py` `require_csrf_header`
- [ ] API キー（接頭辞で探して、ハッシュを定数時間比較。平文は発行時に 1 回だけ表示） — `app/services/auth_service.py` `authenticate_api_key()`, `app/services/admin_service.py` `issue_api_key()`
- [ ] ロールと権限の対応表を 1 か所に（RBAC） — `app/core/permissions.py`
- [ ] 401（誰か分からない）と 403（権限がない）の違い。403 では「必要な権限」を返す — `app/dependencies.py`

## 7. セキュリティの強化

- [ ] セキュリティヘッダー（`X-Content-Type-Options`・`X-Frame-Options`・`Content-Security-Policy`・`Referrer-Policy`・HSTS） — `app/middleware/security_headers.py`, `frontend/next.config.ts`
- [ ] `TrustedHostMiddleware`（Host ヘッダーの偽装対策） — `app/main.py`
- [ ] CORS の許可リスト — `app/main.py`
- [ ] リクエスト本文のサイズ上限（読む前に断る） — `app/middleware/body_size.py`
- [ ] レート制限（ログイン・取り込み） — `app/infra/rate_limit.py`
- [ ] 500 エラーの詳細を利用者に見せない（ログだけ）。request_id で突き合わせ — `app/core/exception_handlers.py`
- [ ] `/metrics` を特定の IP からだけ見られるようにする — `app/main.py`
- [ ] 本番では仕様書（`/docs`）を非公開・開発用の秘密鍵では起動しない — `app/main.py`, `app/core/config.py`
- [ ] 監査ログ（誰が・いつ・どこから・何を変えたか） — `app/repositories/audit_log_repository.py`, `app/services/audit.py`
- [ ] コンテナを root で動かさない — `backend/Dockerfile`

## 8. エラー設計

- [ ] エラーの形を 1 つに統一（`{"error": {"code", "message", "details", "request_id"}}`） — `app/core/exception_handlers.py`
- [ ] 機械向けのエラーコード（文字列）と、人向けのメッセージを分ける — `app/core/errors.py`
- [ ] `details` に「なぜダメか」を入れる（許可されている組み合わせ・最新の ETag・必要な権限） — `app/services/link_service.py` など
- [ ] 一括処理で行ごとに結果を返す（207 Multi-Status / 取り込みの `rejected`） — `app/services/node_service.py`, `app/services/telemetry_service.py`
- [ ] エラーコード一覧をコードから自動生成（ドキュメントが古くならない） — `scripts/gen_docs.py`

## 9. 監視システムの業務ロジック

- [ ] アラームの集約（同じ障害の繰り返しは 1 件にまとめて回数を数える） — `app/services/alarm_engine.py` `raise_alarm()`
- [ ] 根本原因の判定と派生アラームの抑止（冗長構成を考慮） — `app/services/alarm_engine.py` `find_root_cause()`
- [ ] 根本原因の復旧で派生を再判定 — `app/services/alarm_engine.py` `clear_alarm()`
- [ ] 障害マスク（計画工事中のアラームを隠す。期間が過ぎれば自動で無効） — `app/services/mask_service.py`, `003_monitoring.sql`
- [ ] しきい値アラームとヒステリシス（自動発報・自動復旧） — `app/services/telemetry_service.py` `_evaluate()`
- [ ] 稼働状態を保存せずに計算する — `004_status_views.sql`
- [ ] 影響範囲のシミュレーション（このノードが止まったら？） — `app/services/topology_service.py` `impact()`
- [ ] 冪等な取り込み（再送しても結果が同じ） — `app/repositories/telemetry_repository.py` `upsert_traffic()`

## 10. 運用・観測

- [ ] 構造化ログ（JSON 1 行）と request_id — `app/core/logging.py`, `app/middleware/request_context.py`
- [ ] Prometheus のメトリクス（件数・処理時間のヒストグラム） — `app/infra/metrics.py`
- [ ] ヘルスチェック（生きているか `/health/live`・受け付けられるか `/health/ready`） — `app/main.py`
- [ ] DB の文の時間制限（`statement_timeout`）— 遅い SQL でサーバー全体を止めない — `app/db/pool.py`

## 11. テスト

- [ ] 本物の PostgreSQL に対するテスト（モックでは SQL の誤りを見つけられない） — `tests/conftest.py`
- [ ] テストごとに表を空にする（`TRUNCATE ... RESTART IDENTITY`） — `tests/conftest.py`
- [ ] ASGI のアプリをサーバーを起動せずに呼ぶ（`httpx.ASGITransport`） — `tests/conftest.py`
- [ ] 小さなネットワークを組み立てるフィクスチャ（冗長構成を含む） — `tests/conftest.py` `build_topo()`
- [ ] ステータス・ヘッダー・エラーコードまで確かめる — `tests/test_facilities.py`
- [ ] 業務シナリオのテスト（根本原因 → 派生 → 復旧 → 付け替え） — `tests/test_alarms.py`
- [ ] Lint（ruff）と CI（プッシュのたびに自動テスト） — `pyproject.toml`, `.github/workflows/ci.yml`

## 12. フロントエンド（Next.js）

- [ ] API クライアントを 1 か所に（トークン付与・401 で自動更新して再送・エラーの変換） — `frontend/lib/api.ts`
- [ ] 同時に何本 401 になってもトークン更新は 1 回だけ（Promise を共有） — `frontend/lib/api.ts` `refreshAccessToken()`
- [ ] ETag を受け取って `If-Match` で送り返す・412 のときの画面 — `frontend/app/nodes/[id]/page.tsx`
- [ ] 一定間隔での取り直し（ポーリング）。タブが見えていないときは止める — `frontend/components/ui.tsx` `useFetch()`
- [ ] 絞り込み条件を URL に持つ（再読み込み・共有しても同じ画面） — `frontend/app/alarms/page.tsx`
- [ ] 権限による表示の出し分け（本当の防御はサーバー） — `frontend/lib/auth-context.tsx`
- [ ] エラー表示（message・項目ごとの理由・request_id） — `frontend/components/ui.tsx` `ErrorMessage`
- [ ] SVG でグラフを描く（色だけに頼らない・表でも見られる） — `frontend/components/charts.tsx`

---

## 手を動かす練習

読み終わったら、次のような改修を自分でやってみると理解が深まります（テストも書く）。

1. ノードに `location_note`（設置場所のメモ）を追加する — マイグレーション 005 → models → repositories → schemas → 画面
2. `GET /sites/{id}/nodes`（局舎の中のノード一覧）を追加する
3. アラームの「担当者」を割り当てる API（`POST /alarms/{id}/assign`）と履歴イベントを追加する
4. 障害マスクの範囲に「ノード種別」（例: 関東の RU すべて）を追加する — `matching_mask()` を変更
5. 取り込み API に `Idempotency-Key` ヘッダーを付けたら、同じキーの 2 回目は保存せずに前回の結果を返す
6. レート制限をメモリから PostgreSQL（または Redis）に移し、サーバーを 2 台にしても効くようにする
