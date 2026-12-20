# 学ぶことリスト

コードを読みながらチェックを入れていく一覧です。各項目に「どのファイルを読めばよいか」を付けています。
パスは `backend/` `frontend/` からの相対パスです。

## 読む順番（おすすめ）

```mermaid
flowchart LR
    A["① 1 本のリクエストを追う<br/>docs/REQUEST_RESPONSE.md"] --> B["② 入口<br/>app/main.py"]
    B --> C["③ 単純な CRUD<br/>modules/facilities/router.py"]
    C --> D["④ 層を分けた CRUD<br/>modules/nodes/<br/>router → service → repo"]
    D --> E["⑤ 認証・権限<br/>api/deps.py<br/>modules/auth/"]
    E --> F["⑥ 業務の中心<br/>modules/alarms/engine.py"]
    F --> G["⑦ SQL の応用<br/>db/migrations/*.sql<br/>modules/topology/"]
    G --> H["⑧ テストで動きを確かめる<br/>tests/"]
    H --> I["⑨ 画面側<br/>frontend/lib/api.ts"]
```

各段階で、そのファイルのテスト（`backend/tests/`）も一緒に読むと「何を保証しているか」が分かります。

---

## 1. Web システムの基本

- [ ] HTTP のリクエスト（メソッド・URL・ヘッダー・本文）とレスポンス（ステータス・ヘッダー・本文） — `docs/REQUEST_RESPONSE.md`
- [ ] REST の考え方: 名詞の URL（`/nodes/22`）＋ 動詞のメソッド（GET / POST / PATCH / DELETE） — `docs/API_ENDPOINTS.md`
- [ ] 動詞的な操作の表し方（`POST /alarms/8/ack`、`POST /masks/3/cancel`） — `app/modules/alarms/router.py`
- [ ] ステータスコードの使い分け（200 / 201 / 204 / 207 / 304 / 400 / 401 / 403 / 404 / 409 / 412 / 422 / 428 / 429） — `docs/ERROR_CODES.md`
- [ ] `Location` ヘッダー（作ったものの URL を返す） — `app/api/http.py` `created()`
- [ ] 一覧の全件数を `X-Total-Count` ヘッダーで返す — `app/modules/nodes/router.py`
- [ ] CSV のダウンロード（`Content-Type: text/csv`・`Content-Disposition`・Excel 用の BOM） — `app/modules/alarms/router.py` `export_csv()`
- [ ] 人（ブラウザ）と機械（収集装置）で認証方法を分ける — `app/api/deps.py`
- [ ] 同じオリジンへのプロキシで CORS を不要にする — `frontend/next.config.ts`

## 2. FastAPI

- [ ] アプリの組み立て（ルーター登録・ミドルウェア・例外ハンドラー） — `app/main.py`
- [ ] `lifespan`（起動時に DB 接続プールを作り、終了時に閉じる） — `app/main.py`
- [ ] `APIRouter` と `include_router(..., prefix="/api/v1")` で機能ごとのルーターを 1 つずつ登録する（URL → どのファイルのコントローラーか） — `app/main.py` `create_app()`
- [ ] パスパラメーター・クエリパラメーターの型と制約（`Annotated[int, Path(ge=1)]`、`Query(max_length=…)`） — `app/modules/nodes/router.py`
- [ ] `Literal` で許可する値を限定（`sort: Literal["name", "-utilization"]`） — `app/modules/links/router.py`
- [ ] `Depends` による依存関係の注入（DB 接続・ログイン中の人） — `app/api/deps.py`
- [ ] 依存関係を作る関数（`require("mask:write")` のように引数を取る） — `app/api/deps.py` `require()`
- [ ] クラスを依存関係にして、たくさんのクエリ条件をまとめる — `app/modules/alarms/router.py` `AlarmQuery`
- [ ] `response_model` で返す形を決める（余計な列を返さない） — 各 `router.py`
- [ ] ヘッダーの読み取り（`If-Match`・`X-API-Key`） — `app/api/http.py`, `app/api/deps.py`
- [ ] フォーム形式の受信（`OAuth2PasswordRequestForm`） — `app/modules/auth/router.py`
- [ ] `Response` を引数に取ってヘッダーやステータスを変える — `app/api/http.py`
- [ ] `StreamingResponse`（大きなデータを少しずつ返す） — `app/modules/alarms/router.py`
- [ ] OpenAPI（`/docs`）が型定義から自動で作られること。本番では非公開にする — `app/main.py`

## 3. 入力の検証（Pydantic）

- [ ] `BaseModel` と `Field`（`min_length`・`ge`・`pattern`） — `app/modules/nodes/schemas.py`
- [ ] 知らない項目を拒否する（`extra="forbid"`。`id` や `version` を送り込まれない＝マスアサインメント対策） — `app/api/schemas.py` `InputModel`
- [ ] 特別な型（`IPvAnyAddress`・`EmailStr`・タイムゾーン付き `datetime`） — `app/modules/nodes/schemas.py`, `app/modules/masks/router.py`
- [ ] 複数項目にまたがるチェック（`@model_validator`。例: 「ID か名前のどちらか一方」「終了は開始より後」） — `app/modules/alarms/router.py` `SourceIn`
- [ ] 検証エラーを「項目ごとの理由」に変換して返す — `app/api/exception_handlers.py`
- [ ] 環境変数を型付きの設定にする（`pydantic-settings`）。本番で危ない設定なら起動させない — `app/core/config.py`

## 4. CRUD と生の SQL（asyncpg）

- [ ] コネクションプール（毎回接続を作らずに使い回す）と、リクエストごとの貸し出し・返却 — `app/db/pool.py`
- [ ] プレースホルダー `$1, $2`（文字列連結で SQL を作らない＝SQL インジェクション対策） — すべての SQL
- [ ] 部分更新の SQL を安全に組み立てる（列名は許可リストからだけ） — `app/api/sql.py` `build_update_set()`
- [ ] 条件の組み立て（`Where` クラス） — `app/api/sql.py`
- [ ] `RETURNING`（INSERT / UPDATE した結果をそのまま返す） — `app/modules/nodes/repo.py`
- [ ] トランザクション（全部成功か、全部取り消しか） — `app/modules/nodes/service.py`
- [ ] SAVEPOINT（一括登録で 1 件だけ失敗しても他は残す） — `app/modules/nodes/service.py` `bulk_create()`
- [ ] 制約違反（一意・外部キー）を、制約名でエラーコードに変換 — `app/modules/nodes/service.py` `translate_db_error()`
- [ ] 楽観ロック（`WHERE id = $1 AND version = $2` が 0 行なら他の人が先に更新した） — `app/modules/nodes/repo.py`
- [ ] オフセット方式のページング（ページ番号で飛べる。データが増えると遅い・ずれる） — `app/modules/nodes/router.py`
- [ ] カーソル方式のページング（`(重要度, 時刻, id) < (…)`。速くてずれない） — `app/modules/alarms/router.py`, `app/api/pagination.py`
- [ ] マイグレーション（SQL ファイルを順番に 1 回だけ流す。適用済みを表に記録） — `app/db/migrate.py`

## 5. SQL の応用（PostgreSQL）

- [ ] CHECK 制約・正規表現での形式チェック — `db/migrations/002_facilities.sql`
- [ ] 複合外部キー（「このインターフェースは本当にこのノードのものか」を DB が保証） — `002_facilities.sql`
- [ ] トリガー（1 つのインターフェースにリンクは 1 本だけ） — `002_facilities.sql` `ensure_interfaces_free`
- [ ] 生成列（`layer` を `node_type` から自動計算・`source_key`） — `002`, `003`
- [ ] `inet` 型と CIDR 検索（`mgmt_ip <<= '10.0.0.0/24'`） — `app/modules/nodes/repo.py`
- [ ] `jsonb`（装置ごとに違う属性） — `002_facilities.sql`
- [ ] 部分ユニークインデックス（「発生中」のアラームだけ一意） — `003_monitoring.sql`
- [ ] UPSERT（`INSERT ... ON CONFLICT DO UPDATE`）で集約・冪等な取り込み — `app/modules/alarms/engine.py`, `app/modules/telemetry/router.py`
- [ ] `RETURNING (xmax = 0)` で「新規か更新か」を判定（パーティション表では使えないので別の方法） — `engine.py` / `telemetry/router.py` のコメント
- [ ] `UNNEST` で配列を表に展開して一括 INSERT — `app/modules/telemetry/router.py`
- [ ] `COPY` で大量データを高速投入 — `scripts/seed.py`
- [ ] 宣言的パーティション（月ごとの表） — `003_monitoring.sql`
- [ ] 範囲型 `tstzrange` と `@>`（期間に今が含まれるか）・GiST インデックス — `003_monitoring.sql` `masks`
- [ ] SQL 関数（`matching_mask()`） — `003_monitoring.sql`
- [ ] ビュー（状態を保存せずに毎回計算） — `004_status_views.sql`
- [ ] 再帰 CTE（上流をたどる・到達可能性・`CYCLE` 句でループ防止） — `004_status_views.sql`, `app/modules/topology/router.py`
- [ ] 幅優先探索で最短経路（配列に通ったノードを貯める） — `app/modules/topology/router.py` `path()`
- [ ] `LATERAL`（各リンクの最新サンプルを 1 件ずつ取る） — `app/modules/links/router.py`
- [ ] 時系列の集計（`date_bin`・`percentile_cont`・`generate_series` で 0 件の時間帯も出す） — `telemetry/router.py`, `dashboard/router.py`
- [ ] `FILTER (WHERE …)` で 1 回の集計から複数の件数 — `app/modules/dashboard/router.py`
- [ ] トランザクションを ROLLBACK する「お試し実行」 — `app/modules/masks/router.py` `preview()`

## 6. 認証・認可

- [ ] パスワードは bcrypt でハッシュ化して保存（元に戻せない・わざと遅い） — `app/core/security.py`
- [ ] 存在しないユーザーでも同じ時間をかける（ユーザーの有無を推測させない） — `app/modules/auth/service.py` `dummy_verify`
- [ ] ログイン失敗の回数でアカウントをロック（423 + `Retry-After`） — `app/modules/auth/service.py`
- [ ] JWT（署名・有効期限・発行者・対象の検証） — `app/core/security.py`
- [ ] JWT の中の権限を信じず、毎回 DB で有効か確認（無効化を即時反映） — `app/api/deps.py`
- [ ] アクセストークン（短命・メモリ）とリフレッシュトークン（長命・HttpOnly Cookie）の使い分け — `app/modules/auth/`, `frontend/lib/api.ts`
- [ ] リフレッシュトークンの使い捨て（ローテーション）と、再利用の検知（盗難とみなして系統ごと無効化） — `app/modules/auth/service.py`
- [ ] CSRF 対策（Cookie を使う API にカスタムヘッダーを必須にする） — `app/api/deps.py` `require_csrf_header`
- [ ] API キー（接頭辞で探して、ハッシュを定数時間比較。平文は発行時に 1 回だけ表示） — `app/api/deps.py`, `app/modules/admin/router.py`
- [ ] ロールと権限の対応表を 1 か所に（RBAC） — `app/core/permissions.py`
- [ ] 401（誰か分からない）と 403（権限がない）の違い。403 では「必要な権限」を返す — `app/api/deps.py`

## 7. セキュリティの強化

- [ ] セキュリティヘッダー（`X-Content-Type-Options`・`X-Frame-Options`・`Content-Security-Policy`・`Referrer-Policy`・HSTS） — `app/middleware/security_headers.py`, `frontend/next.config.ts`
- [ ] `TrustedHostMiddleware`（Host ヘッダーの偽装対策） — `app/main.py`
- [ ] CORS の許可リスト — `app/main.py`
- [ ] リクエスト本文のサイズ上限（読む前に断る） — `app/middleware/body_size.py`
- [ ] レート制限（ログイン・取り込み） — `app/infra/rate_limit.py`
- [ ] 500 エラーの詳細を利用者に見せない（ログだけ）。request_id で突き合わせ — `app/api/exception_handlers.py`
- [ ] `/metrics` を特定の IP からだけ見られるようにする — `app/main.py`
- [ ] 本番では仕様書（`/docs`）を非公開・開発用の秘密鍵では起動しない — `app/main.py`, `app/core/config.py`
- [ ] 監査ログ（誰が・いつ・どこから・何を変えたか） — `app/infra/audit.py`
- [ ] コンテナを root で動かさない — `backend/Dockerfile`

## 8. エラー設計

- [ ] エラーの形を 1 つに統一（`{"error": {"code", "message", "details", "request_id"}}`） — `app/api/exception_handlers.py`
- [ ] 機械向けのエラーコード（文字列）と、人向けのメッセージを分ける — `app/core/errors.py`
- [ ] `details` に「なぜダメか」を入れる（許可されている組み合わせ・最新の ETag・必要な権限） — `app/modules/links/router.py` など
- [ ] 一括処理で行ごとに結果を返す（207 Multi-Status / 取り込みの `rejected`） — `app/modules/nodes/service.py`, `telemetry/router.py`
- [ ] エラーコード一覧をコードから自動生成（ドキュメントが古くならない） — `scripts/gen_docs.py`

## 9. 監視システムの業務ロジック

- [ ] アラームの集約（同じ障害の繰り返しは 1 件にまとめて回数を数える） — `app/modules/alarms/engine.py` `raise_alarm()`
- [ ] 根本原因の判定と派生アラームの抑止（冗長構成を考慮） — `engine.py` `find_root_cause()`
- [ ] 根本原因の復旧で派生を再判定 — `engine.py` `clear_alarm()`
- [ ] 障害マスク（計画工事中のアラームを隠す。期間が過ぎれば自動で無効） — `app/modules/masks/router.py`, `003_monitoring.sql`
- [ ] しきい値アラームとヒステリシス（自動発報・自動復旧） — `app/modules/telemetry/router.py`
- [ ] 稼働状態を保存せずに計算する — `004_status_views.sql`
- [ ] 影響範囲のシミュレーション（このノードが止まったら？） — `app/modules/topology/router.py` `impact()`
- [ ] 冪等な取り込み（再送しても結果が同じ） — `app/modules/telemetry/router.py`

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

1. ノードに `location_note`（設置場所のメモ）を追加する — マイグレーション 005 → schemas → repo → 画面
2. `GET /sites/{id}/nodes`（局舎の中のノード一覧）を追加する
3. アラームの「担当者」を割り当てる API（`POST /alarms/{id}/assign`）と履歴イベントを追加する
4. 障害マスクの範囲に「ノード種別」（例: 関東の RU すべて）を追加する — `matching_mask()` を変更
5. 取り込み API に `Idempotency-Key` ヘッダーを付けたら、同じキーの 2 回目は保存せずに前回の結果を返す
6. レート制限をメモリから PostgreSQL（または Redis）に移し、サーバーを 2 台にしても効くようにする
