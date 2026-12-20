# NOC Console — FastAPI 学習用 ネットワーク監視システム

携帯網（5G / LTE）の**ノード・リンクの台帳**、**トラフィックの観測**、**障害（アラーム）の管理**、**障害マスク**を行う、
監視センター向けシステムを模した学習用のアプリケーションです。
「HTTP リクエストを受けて、処理して、レスポンスを返す」しくみを、実際の業務に近い題材で読めるように作っています。

> 学習用の架空のシステムです。実在する事業者・製品のシステムを再現したものではなく、関係もありません。
> 以前の EC サイト版は `ec-marketplace` ブランチに残しています。

```mermaid
flowchart LR
    OP[オペレーター<br/>ブラウザ] -- 画面 --> FE[監視コンソール<br/>Next.js]
    FE -- "REST API（JWT）" --> API[FastAPI]
    COL[収集装置・EMS<br/>シミュレーター] -- "REST API（API キー）" --> API
    API -- 生の SQL --> DB[(PostgreSQL)]
```

## できること

| 機能 | 内容 | 主な API |
|---|---|---|
| 設備の台帳（CRUD） | エリア・局舎・ノード（AMF / UPF / ルーター / CU / DU / RU / gNB / eNB …）・インターフェース・リンク | `/areas` `/sites` `/nodes` `/links` |
| リンクの登録ルール | 種別ごとにつなげる装置の組み合わせを検証（例: フロントホールは RU → DU だけ） | `POST /links` |
| トポロジー | 上流経路・影響範囲（このノードが止まったら？）・最短経路 | `/topology` `/nodes/{id}/upstream` `/nodes/{id}/impact` |
| トラフィック観測 | 収集装置から一括取り込み（冪等）・時系列の集計・95 パーセンタイル・使用率ランキング | `/telemetry/*` `/links/{id}/traffic` |
| アラーム | 発報・集約・確認・復旧・コメント・CSV 出力。しきい値超過で自動発報・自動復旧 | `/alarms` |
| 根本原因の抑止 | 上流の障害による「派生」アラームを自動で隠す（冗長構成を考慮） | `/alarms` |
| 障害マスク | 計画工事中のアラームを範囲・期間・種別で隠す。作成前にプレビュー | `/masks` |
| 稼働状態 | アラームとトポロジーから 正常 / 劣化 / 停止 / 圏外 を計算 | 各一覧の `oper_state` |
| ダッシュボード | 重要度別の件数・設備の状態・24 時間の発生件数 | `/dashboard` |
| 管理 | 利用者・ロール・API キー・しきい値・監査ログ | `/admin/*` `/thresholds` |

## 起動

### Docker で（いちばん簡単）

```bash
docker compose up --build -d
docker compose exec api python -m scripts.seed          # サンプルデータ（46 台・76 本・24 時間分の観測データ）
docker compose --profile sim up -d simulator            # 60 秒ごとにデータを送るシミュレーター（任意）
```

- 監視コンソール: http://localhost:3000
- API 仕様書（Swagger UI）: http://localhost:8000/docs

### ローカルで

```bash
# PostgreSQL 16 を用意して noc / noc_test データベースを作っておく
cd backend
pip install -r requirements-dev.txt
cp .env.example .env
python -m app.db.migrate         # 表を作る
python -m scripts.seed           # サンプルデータ
uvicorn app.main:app --reload    # http://localhost:8000

cd ../frontend
npm ci
npm run dev                      # http://localhost:3000

# 別のターミナルで（任意）: リクエストとレスポンスを 1 行ずつ表示しながら送り続ける
cd backend && python -m scripts.simulate --interval 10 --verbose
```

### ログイン（シードの利用者・パスワードはすべて `Password123`）

| メール | ロール | できること |
|---|---|---|
| `viewer@example.com` | 閲覧 | 見るだけ |
| `operator@example.com` | 監視オペレーター | アラームの確認・復旧・コメント、障害マスク |
| `engineer@example.com` | 設備担当 | ＋ ノード・リンクの登録・変更 |
| `admin@example.com` | 管理者 | ＋ 利用者・API キー・しきい値・監査ログ |

シミュレーター用の API キーは開発専用の固定値です（`scripts/seed.py` の `DEFAULT_SIM_KEY`。本番では使えません）。

## テスト

```bash
cd backend
ruff check app tests scripts
pytest -q                        # 本物の PostgreSQL（noc_test）に対して 42 件

cd ../frontend
npm run typecheck && npm run build
```

## ドキュメント

| ファイル | 内容 |
|---|---|
| [docs/REQUEST_RESPONSE.md](docs/REQUEST_RESPONSE.md) | **最初に読む**: 1 本のリクエストがどのファイルを通ってレスポンスになるか（実際の HTTP のやり取りつき） |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 構成・ネットワークのモデル・アラーム処理・稼働状態の計算・認証・表の関係（図） |
| [docs/LEARNING.md](docs/LEARNING.md) | 学ぶことのチェックリスト（項目ごとに読むファイル付き）と練習問題 |
| [docs/API_ENDPOINTS.md](docs/API_ENDPOINTS.md) | 全エンドポイントと、それを処理する関数（自動生成） |
| [docs/ERROR_CODES.md](docs/ERROR_CODES.md) | エラーコードとステータスの一覧（自動生成） |

ドキュメントの自動生成: `cd backend && python -m scripts.gen_docs`

## ディレクトリ

1 本のリクエストは、どの機能も **コントローラー → サービス → リポジトリ → PostgreSQL** の順に進みます。

```text
backend/
  app/main.py            入口（ミドルウェアの登録・コントローラーを 1 つずつ include_router）
  app/controllers/       ① コントローラー層: URL → 関数。ステータス・ヘッダーを決める（HTTP のことだけ）
  app/services/          ② サービス層: 業務のルール・トランザクション・エラーコード
  app/repositories/      ③ リポジトリ層: 生の SQL。結果をモデルに詰めて返す
  app/models/            ④ モデル層: DB から取り出したデータの形（dataclass）
  app/schemas/           ⑤ スキーマ層: API の入出力の形（Pydantic）
  app/dependencies.py    Depends の部品（DB 接続・ログイン中の人・権限）
  app/db/migrations/     表・ビュー・関数・トリガーの SQL
  scripts/               seed.py（サンプルデータ）・simulate.py（API を呼ぶ側）・gen_docs.py
  tests/                 pytest
frontend/
  lib/api.ts             API クライアント（全リクエストがここを通る）
  app/<画面>/page.tsx      画面
  components/            表示部品・SVG のグラフ
```
