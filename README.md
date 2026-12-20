# reading-1 — FastAPI を「読んで」学ぶためのタスク管理アプリ

チーム向けタスク管理アプリ **TaskBoard** です。
「実務の Web システムで絶対に必要なオーソドックスな機能」を、**ORM を使わず生 SQL** で実装し、
すべてのファイルに日本語で「なぜこう書くのか」のコメントを入れています。

| 対象 | 技術 |
|---|---|
| バックエンド | FastAPI / asyncpg（生 SQL）/ PostgreSQL 16 / PyJWT / bcrypt |
| フロントエンド | Next.js 16（App Router）/ React 19 / TypeScript |
| 実行環境 | Docker Compose |

## 📚 まずここから

1. **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** — 図で全体像（レイヤー構成・リクエストの流れ・認証フロー・ER 図・ライブラリの用途）
2. **[docs/LEARNING.md](docs/LEARNING.md)** — 学ぶべきことのチェックリスト＋どのファイルを読めばいいか＋改造課題
3. **[docs/ERROR_CODES.md](docs/ERROR_CODES.md)** — エラーコード一覧とステータスコードの考え方

## 実装している機能

- **CRUD**: プロジェクト / タスク / コメント / メンバー / ユーザー（ページネーション・絞り込み・並び替え・集計）
- **DB 操作（生 SQL）**: JOIN、サブクエリ、ウィンドウ関数、CTE、FILTER 集計、トランザクション、行ロック、楽観的ロック、マイグレーション
- **認証**: 登録 / ログイン / JWT アクセストークン / リフレッシュトークン（httpOnly Cookie・ローテーション・再利用検知）/ ログアウト / パスワード変更 / アカウントロック
- **認可**: ロールベース（admin）＋リソースベース（プロジェクトのオーナー・メンバー）、存在を隠す 404
- **セキュリティ**: セキュリティヘッダー、CSP、CORS、CSRF 対策、TrustedHost、ボディサイズ制限、レート制限、SQL インジェクション対策、マスアサインメント対策、ユーザー列挙対策、監査ログ
- **エラー設計**: 30 種類以上のエラーコード、全エラー共通の JSON 形式、request_id による追跡
- **運用**: 構造化（JSON）ログ、ヘルスチェック（live / ready）、Docker
- **テスト**: 実 DB を使った API テスト 36 件（攻撃・権限・競合のケースを含む）

## 起動方法

### A. Docker Compose（おすすめ）

```bash
docker compose up --build
# 別ターミナルでサンプルデータを投入
docker compose exec backend python -m scripts.seed
```

- 画面: http://localhost:3000 （`alice@example.com` / `Password123` でログイン）
- API 仕様書（Swagger UI）: http://localhost:8000/docs

| サンプルユーザー | 役割 |
|---|---|
| `admin@example.com` | 管理者（`/api/users` を使える） |
| `alice@example.com` | プロジェクトのオーナー |
| `bob@example.com` | プロジェクトのメンバー |

パスワードはすべて `Password123`。

### B. ローカルで個別に起動

```bash
# PostgreSQL を用意して DB を作成しておく（例: taskboard, taskboard_test）

# バックエンド
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env              # JWT_SECRET を `openssl rand -hex 32` の値に置き換える
python -m app.db.migrate          # テーブル作成
python -m scripts.seed            # サンプルデータ
uvicorn app.main:app --reload     # http://localhost:8000/docs

# テスト（taskboard_test DB を使う）
pytest

# フロントエンド（別ターミナル）
cd frontend
npm install
npm run dev                       # http://localhost:3000
```

## ディレクトリ構成

```
backend/
  app/
    main.py                 ← 入口。ミドルウェア・例外ハンドラ・ルーターの組み立て
    core/
      config.py             ← 設定（環境変数）
      errors.py             ← エラーコード定義・AppError
      security.py           ← bcrypt・パスワードポリシー・JWT・リフレッシュトークン
      rate_limit.py         ← レート制限
      logging.py, context.py← JSON ログ・request_id
    db/
      pool.py               ← 接続プール
      migrate.py            ← マイグレーションランナー
      migrations/001_init.sql
    schemas/                ← pydantic（入出力の型）
    repositories/           ← 生 SQL だけを書く層
    services/               ← 認可・業務ルール・トランザクション
    api/
      deps.py               ← Depends（認証ユーザー・管理者チェック・CSRF・レート制限）
      exception_handlers.py ← 例外 → JSON
      routers/              ← エンドポイント
    middleware/             ← request_id / セキュリティヘッダー / サイズ制限
  tests/                    ← 仕様書として読めるテスト
  scripts/seed.py
frontend/
  lib/api.ts                ← API クライアント（自動リフレッシュ・エラー型）
  lib/auth-context.tsx      ← ログイン状態の共有
  app/                      ← 画面（login / register / projects / tasks）
docs/                       ← 学習用ドキュメント
```

## API 一覧

| メソッド | パス | 説明 | 権限 |
|---|---|---|---|
| POST | `/api/auth/register` | ユーザー登録 | 誰でも |
| POST | `/api/auth/login` | ログイン（フォーム形式） | 誰でも |
| POST | `/api/auth/refresh` | アクセストークン再発行 | Cookie |
| POST | `/api/auth/logout` | ログアウト | Cookie |
| GET | `/api/auth/me` | 自分の情報 | ログイン |
| PUT | `/api/auth/password` | パスワード変更 | ログイン |
| GET | `/api/users` | ユーザー一覧 | admin |
| PATCH | `/api/users/me` | 自分の表示名変更 | ログイン |
| GET / PATCH / DELETE | `/api/users/{id}` | ユーザー参照 / 更新 / 削除 | 本人 or admin / admin / admin |
| GET / POST | `/api/projects` | 自分のプロジェクト一覧 / 作成 | ログイン |
| GET / PATCH / DELETE | `/api/projects/{id}` | 参照 / 更新 / 削除 | メンバー / オーナー / オーナー |
| GET | `/api/projects/{id}/stats` | 状態別の件数集計 | メンバー |
| GET / POST | `/api/projects/{id}/members` | メンバー一覧 / 追加 | メンバー / オーナー |
| DELETE | `/api/projects/{id}/members/{user_id}` | メンバー削除・退出 | オーナー or 本人 |
| GET / POST | `/api/projects/{id}/tasks` | タスク一覧（status, assignee_id, q, sort, limit, offset）/ 作成 | メンバー |
| GET / PATCH / DELETE | `/api/tasks/{id}` | 参照 / 更新（version 必須）/ 削除 | メンバー / メンバー / 作成者 or オーナー |
| GET / POST | `/api/tasks/{id}/comments` | コメント一覧 / 投稿 | メンバー |
| DELETE | `/api/comments/{id}` | コメント削除 | 投稿者 or オーナー |
| GET | `/health/live`, `/health/ready` | ヘルスチェック | 誰でも |
