# 学習チェックリスト

コードを読みながら、理解できたものに `[x]` を付けていきましょう。
各項目に **「どのファイルを読めば分かるか」** を書いています。

おすすめの進め方:
1. まず [ARCHITECTURE.md](ARCHITECTURE.md) の図を眺める
2. 下の「読む順番」に沿ってファイルを開く
3. テスト（`backend/tests/`）を読む → テストは「仕様書」になっている
4. 最後の「改造課題」で手を動かす

---

## 読む順番（おすすめ）

| # | ファイル | ここで分かること |
|---|---|---|
| 1 | `backend/app/main.py` | アプリ全体の組み立て（ミドルウェア・例外・ルーター） |
| 2 | `backend/app/db/migrations/001_init.sql` | どんなデータを扱うか |
| 3 | `backend/app/api/routers/projects.py` | API の入口（一番素直な CRUD） |
| 4 | `backend/app/services/project_service.py` | 認可と業務ルール |
| 5 | `backend/app/repositories/project_repo.py` | 生 SQL |
| 6 | `backend/app/core/errors.py` → `api/exception_handlers.py` | エラーが JSON になるまで |
| 7 | `backend/app/api/deps.py` | 認証ユーザーの取り出し |
| 8 | `backend/app/core/security.py` → `services/auth_service.py` | パスワード・JWT・リフレッシュ |
| 9 | `backend/app/middleware/*` | セキュリティヘッダー・リクエストID・サイズ制限 |
| 10 | `frontend/lib/api.ts` | フロントからの API 呼び出しと自動リフレッシュ |

---

## 1. Web システムの基礎

- [ ] HTTP リクエスト/レスポンスの構造（メソッド・パス・ヘッダー・ボディ・ステータス）
- [ ] HTTP メソッドの使い分け: GET（取得）/ POST（作成）/ PATCH（部分更新）/ PUT（置換）/ DELETE（削除）
- [ ] 冪等性: 同じリクエストを何回送っても結果が同じか（GET・PUT・DELETE は冪等、POST は非冪等）→ `logout` が冪等な理由
- [ ] ステータスコードの意味と使い分け → `docs/ERROR_CODES.md`
- [ ] REST のリソース設計（`/projects/{id}/tasks` のような入れ子）→ `routers/tasks.py`
- [ ] JSON とフォーム（`application/x-www-form-urlencoded`）の違い → `/login` だけフォーム
- [ ] Cookie の属性: `HttpOnly` / `Secure` / `SameSite` / `Path` / `Max-Age` → `routers/auth.py` `_set_refresh_cookie`
- [ ] オリジン（スキーム＋ホスト＋ポート）と同一オリジンポリシー
- [ ] CORS とプリフライト（OPTIONS）→ `main.py` の `CORSMiddleware`
- [ ] リバースプロキシ（Next.js rewrites / nginx）と `X-Forwarded-For` → `next.config.ts`, `deps.py client_ip`
- [ ] ステートレス（JWT）とステートフル（DB のセッション）の違い
- [ ] ヘルスチェック: liveness と readiness の違い → `routers/health.py`

## 2. FastAPI

- [ ] `APIRouter` と `include_router` によるファイル分割 → `main.py`
- [ ] パスパラメータ・クエリパラメータ・ボディの受け取り方 → `routers/tasks.py list_tasks`
- [ ] `Annotated[int, Query(ge=1, le=100)]` による制約付きパラメータ
- [ ] `Query(alias="status")` で Python の予約語・変数名と衝突する名前を扱う
- [ ] pydantic モデルでのリクエスト検証（`Field(min_length=...)`）→ `schemas/*`
- [ ] `response_model` によるレスポンスの整形（余計な列が自動で落ちる）→ `UserOut`
- [ ] `status_code=201` / `204` の指定
- [ ] **依存性注入 `Depends`**: DB 接続・認証ユーザー・権限チェック → `api/deps.py`
- [ ] 依存関数の連鎖（`require_admin` → `get_actor` → `get_conn`）
- [ ] `yield` を使う依存関数（前処理・後処理）→ `db/pool.py get_conn`
- [ ] 依存関数ファクトリ（引数付きの依存関数を作る）→ `deps.py rate_limit`
- [ ] `dependencies=[Depends(...)]`（戻り値を使わない依存関数）
- [ ] `lifespan` で起動・終了時の処理 → `main.py`
- [ ] 例外ハンドラ `add_exception_handler` → `api/exception_handlers.py`
- [ ] `RequestValidationError` を独自形式に変換する
- [ ] ミドルウェア（`BaseHTTPMiddleware` と純粋 ASGI の 2 通り）→ `middleware/*`
- [ ] ミドルウェアの順序（後から追加 = 外側）
- [ ] `OAuth2PasswordBearer` / `OAuth2PasswordRequestForm` と `/docs` の Authorize ボタン
- [ ] `responses=` で `/docs` にエラー形式を表示する → `schemas/common.py error_responses`
- [ ] パスの定義順（`/me` を `/{user_id}` より先に）→ `routers/users.py`
- [ ] 本番で `/docs` を無効化する → `main.py`
- [ ] `async def` と同期処理（bcrypt は CPU を使う。大量アクセス時は `run_in_threadpool` も検討）

## 3. CRUD とデータベース（生 SQL）

- [ ] 接続プールの作成・取得・返却 → `db/pool.py`
- [ ] プレースホルダ `$1, $2` で値を渡す（**文字列連結しない**）
- [ ] `fetch` / `fetchrow` / `fetchval` / `execute` / `executemany` の使い分け
- [ ] `INSERT ... RETURNING` → `user_repo.create`
- [ ] `UPDATE` の結果（`"UPDATE 1"`）で更新件数を判定 → `user_repo.delete`
- [ ] `JOIN` / `LEFT JOIN` の違い（メンバーでないと NULL になる）→ `task_repo.get_with_member_role`
- [ ] 相関サブクエリで件数を取る → `project_repo._SELECT_FOR_USER`
- [ ] ウィンドウ関数 `COUNT(*) OVER()` で一覧と総件数を 1 クエリで → `user_repo.list_users`
- [ ] `LIMIT / OFFSET` によるページネーション（と、大量データでの弱点 → キーセットページネーション）
- [ ] 任意条件の検索 `($2::text IS NULL OR status = $2)` → `task_repo.list_tasks`
- [ ] `ILIKE` による部分一致検索
- [ ] `ORDER BY` を許可リストから組み立てる → `task_repo.SORT_SQL`
- [ ] 動的な `UPDATE SET` を安全に作る → `repositories/_sql.py`
- [ ] 集計: `COUNT(*) FILTER (WHERE ...)` → `project_repo.stats`
- [ ] CTE（`WITH ... AS`）で INSERT 結果に JOIN → `task_repo.create_comment`
- [ ] **トランザクション**（`async with conn.transaction()`）→ `project_service.create_project`
- [ ] トランザクション内で例外を投げるとロールバックされる（だから再利用検知はフラグで後から raise）→ `auth_service.refresh`
- [ ] 行ロック `SELECT ... FOR UPDATE` で競合を防ぐ → `token_repo.get_by_hash_for_update`
- [ ] **楽観的ロック**（version 列）→ `task_repo.update_with_version`
- [ ] アトミックな更新（読んでから書かず、`SET count = count + 1` の 1 文で）→ `user_repo.register_failed_login`
- [ ] 制約: `NOT NULL` / `CHECK` / `UNIQUE` / `FOREIGN KEY` → `001_init.sql`
- [ ] 関数インデックス `UNIQUE (lower(email))`
- [ ] `ON DELETE CASCADE` / `ON DELETE SET NULL`
- [ ] インデックスを張る列の選び方（WHERE・JOIN・ORDER BY に使う列）
- [ ] トリガーで `updated_at` を自動更新
- [ ] UNIQUE 違反を捕まえて 409 に変換（「先に SELECT で確認」は競合に弱い）→ `auth_service.register`
- [ ] マイグレーションの仕組み → `db/migrate.py`
- [ ] `JSONB` 列の扱い → `audit_logs.detail`, `pool._init_connection`
- [ ] （発展）`EXPLAIN ANALYZE` で実行計画を見る

## 4. 認証（Authentication: あなたは誰？）

- [ ] パスワードは平文でもただのハッシュでもなく **bcrypt** で保存する理由 → `core/security.py`
- [ ] bcrypt の 72 バイト制限
- [ ] パスワードポリシー（理由をすべて返す）→ `validate_password_policy`
- [ ] JWT の構造（ヘッダー.ペイロード.署名）と標準クレーム `sub / exp / iat / iss / aud / jti`
- [ ] JWT 検証時に `algorithms` を固定する理由（`alg: none` 攻撃）
- [ ] アクセストークン（短命・JWT）とリフレッシュトークン（長命・DB 管理）の役割分担
- [ ] リフレッシュトークンを **ハッシュ化して** DB 保存する理由
- [ ] リフレッシュトークンのローテーションと**再利用検知**（family_id）
- [ ] トークンの置き場所: アクセス=メモリ、リフレッシュ=httpOnly Cookie → `frontend/lib/api.ts`
- [ ] ページ再読み込み時のセッション復元 → `frontend/lib/auth-context.tsx`
- [ ] 401 を受けたら自動リフレッシュして再試行・同時リフレッシュの抑止 → `api.ts refreshAccessToken`
- [ ] ログアウト = リフレッシュトークンの失効（JWT は失効できない点に注意）
- [ ] パスワード変更時に全セッションを失効させる → `auth_service.change_password`
- [ ] ユーザー列挙対策（エラーを同じにする・ダミーハッシュで時間を揃える）→ `auth_service.login`
- [ ] アカウントロック（失敗回数）と `423 Locked` + `Retry-After`

## 5. 認可（Authorization: 何をしてよい？）

- [ ] 401 と 403 の違い
- [ ] ロールベース（RBAC: admin / user）→ `deps.require_admin`, `user_service`
- [ ] リソースベース（プロジェクトのメンバー・オーナー）→ `project_service.require_member / require_owner`
- [ ] 存在を隠すための 404（IDOR 対策）→ `project_service` 冒頭コメント
- [ ] 「作成者 or オーナー」のような複合条件 → `task_service.delete_task`
- [ ] JWT の role を信じず DB で毎回確認する設計と、そのトレードオフ → `deps.get_actor`
- [ ] 管理者が自分自身を降格・削除できないようにする → `user_service.update_by_admin`
- [ ] マスアサインメント対策（`extra="forbid"`、本人用と管理者用でスキーマを分ける）→ `schemas/user.py`
- [ ] 監査ログ（誰が・いつ・何を）→ `audit_repo`

## 6. セキュリティ強化

- [ ] **SQL インジェクション**: プレースホルダ・許可リスト → `tests/test_security.py`
- [ ] **XSS**: React の自動エスケープ・CSP・トークンを localStorage に置かない
- [ ] **CSRF**: `SameSite=Strict` Cookie ＋ 独自ヘッダー必須 → `deps.require_csrf_header`
- [ ] **クリックジャッキング**: `X-Frame-Options: DENY` / `frame-ancestors 'none'`
- [ ] セキュリティヘッダー一式 → `middleware/security_headers.py`（表で解説あり）
- [ ] `Strict-Transport-Security`（HSTS）は HTTPS の本番だけ
- [ ] API レスポンスに `Cache-Control: no-store`
- [ ] Host ヘッダー攻撃対策 `TrustedHostMiddleware`
- [ ] CORS で `*` を使わない（Cookie を使うなら仕様上も不可）
- [ ] リクエストボディサイズ制限（DoS 対策）→ `middleware/body_size.py`
- [ ] レート制限（IP 単位）とその限界（複数台構成では Redis 等が必要）→ `core/rate_limit.py`
- [ ] 秘密情報を環境変数で渡す・`.env` をコミットしない → `.gitignore`, `core/config.py`
- [ ] 設定の型チェックで「秘密鍵が短い」まま起動させない（`min_length=32`）
- [ ] サーバー情報を隠す（`--no-server-header`, `poweredByHeader: false`）
- [ ] 本番で `/docs` を隠す
- [ ] 500 エラーで内部情報（スタックトレース・SQL）を返さない
- [ ] バリデーションエラーで入力値（パスワード等）をエコーしない → `validation_error_handler`
- [ ] ログに秘密情報・クエリ文字列を出さない → `middleware/request_context.py`
- [ ] 外部から来た `X-Request-ID` を検証する（ログインジェクション対策）
- [ ] コンテナを root で動かさない → `backend/Dockerfile`
- [ ] （発展）OWASP Top 10 を読んで、このアプリで対策済み/未対策を整理する

## 7. エラー設計

- [ ] エラーコード（機械向け）とメッセージ（人向け）を分ける → `core/errors.py`
- [ ] 全エラー共通のレスポンス形式 `{"error": {code, message, details, request_id}}`
- [ ] サービス層は HTTPException ではなく `AppError` を投げる（HTTP から独立させる）
- [ ] `details` に項目ごとの理由を入れる（バリデーション・パスワードポリシー・楽観的ロック）
- [ ] 404/405 などフレームワーク由来のエラーも同じ形式にする
- [ ] DB 例外（UNIQUE 違反・接続不可）の変換
- [ ] 想定外の例外をミドルウェアで最終キャッチする理由 → `middleware/request_context.py`
- [ ] `request_id` でクライアントのエラー表示とサーバーログを結びつける
- [ ] フロントでエラーコードごとに挙動を変える（EXPIRED→リフレッシュ、CONFLICT→再読み込み）
- [ ] `Retry-After` ヘッダー（429 / 423）

## 8. ログ・運用

- [ ] 構造化ログ（JSON 1 行 1 イベント）→ `core/logging.py`
- [ ] `contextvars` でリクエストごとの値を引き回す → `core/context.py`
- [ ] アクセスログ（メソッド・パス・ステータス・処理時間）
- [ ] 4xx は info、5xx は error（アラートの対象を絞る）
- [ ] Docker Compose（DB のヘルスチェック待ち）→ `docker-compose.yml`
- [ ] マルチステージビルド → `frontend/Dockerfile`

## 9. テスト

- [ ] 実 DB を使った API テスト（生 SQL ごと検証）→ `tests/conftest.py`
- [ ] テストごとに TRUNCATE してデータを独立させる
- [ ] `httpx.AsyncClient` + `ASGITransport` でサーバーを立てずにテスト
- [ ] 正常系だけでなく「権限がない」「競合する」「攻撃される」ケースを書く → `test_crud_and_authz.py`, `test_security.py`

## 10. フロントエンド（Next.js）

- [ ] App Router のファイル構成（`app/projects/[id]/page.tsx` → `/projects/123`）
- [ ] `"use client"` とクライアントコンポーネント
- [ ] `useParams` / `useRouter` / `useSearchParams`（と Suspense の必要性）
- [ ] Context でログイン状態を共有 → `lib/auth-context.tsx`
- [ ] API レスポンスに TypeScript の型を付ける → `lib/api.ts`
- [ ] rewrites によるプロキシ → `next.config.ts`
- [ ] フロント側のセキュリティヘッダー・CSP

---

## 改造課題（手を動かして定着させる）

難易度: ★ 簡単 〜 ★★★ 難しい

1. ★ タスクに `labels`（文字列）列を追加する（マイグレーション `002_*.sql` → schema → repo → service → router → テスト）
2. ★ `GET /api/users/me/tasks`：自分が担当のタスクを全プロジェクト横断で取得する
3. ★ プロジェクト一覧に `q`（名前の部分一致）検索を追加する
4. ★★ 監査ログを閲覧する管理者用 API `GET /api/admin/audit-logs` を作る（ページネーション・action で絞り込み）
5. ★★ ページネーションを `OFFSET` 方式から**キーセット方式**（`WHERE id < $cursor`）に変える
6. ★★ プロジェクトメンバーの役割を変更する API（member → owner の移譲）をトランザクションで実装する
7. ★★ 「タスクを削除」を**論理削除**（`deleted_at` 列）に変え、一覧から除外する
8. ★★ レート制限を Redis に置き換える（docker-compose に redis を追加）
9. ★★★ メール認証（登録直後は `is_verified=false`、確認トークン付き URL で有効化）を実装する
10. ★★★ パスワードリセット（期限付きの使い捨てトークンをハッシュで保存）を実装する
11. ★★★ bcrypt を `run_in_threadpool` で実行し、ログイン API を負荷試験（locust など）で比較する
12. ★★★ 同じ機能を SQLAlchemy（ORM）で書き直して、生 SQL との違いを比較する
