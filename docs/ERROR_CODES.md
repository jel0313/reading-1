# エラーコード一覧

> `backend/app/core/errors.py` から自動生成（`python -m scripts.gen_docs`）。手で編集しないこと。

すべてのエラーは同じ形で返ります。画面や収集装置は `code` で分岐し、`message` はそのまま表示できます。

```json
{"error": {"code": "LINK_TYPE_NOT_ALLOWED", "message": "このリンク種別では接続できない装置の組み合わせです。",
           "details": [{"link_type": "fronthaul", "allowed_a": ["ru"], "allowed_z": ["du"]}], "request_id": "9f1c..."}}
```

| HTTP | code | message |
|---|---|---|
| 400 | `AUTH_WRONG_CURRENT_PASSWORD` | 現在のパスワードが正しくありません。 |
| 400 | `BAD_REQUEST` | リクエストが不正です。 |
| 400 | `INVALID_CURSOR` | ページングのカーソルが不正です。 |
| 401 | `AUTH_API_KEY_INVALID` | API キーが無効です。 |
| 401 | `AUTH_INVALID_CREDENTIALS` | メールアドレスまたはパスワードが正しくありません。 |
| 401 | `AUTH_NOT_AUTHENTICATED` | ログインが必要です。 |
| 401 | `AUTH_REFRESH_TOKEN_MISSING` | リフレッシュトークンがありません。 |
| 401 | `AUTH_REFRESH_TOKEN_REUSED` | トークンの再利用を検知したため、セッションを無効化しました。 |
| 401 | `AUTH_TOKEN_EXPIRED` | トークンの有効期限が切れています。 |
| 401 | `AUTH_TOKEN_INVALID` | トークンが無効です。 |
| 403 | `AUTH_ACCOUNT_DISABLED` | このアカウントは無効化されています。 |
| 403 | `CSRF_HEADER_MISSING` | 不正なリクエストです（CSRF対策ヘッダーがありません）。 |
| 403 | `PERMISSION_DENIED` | この操作を行う権限がありません。 |
| 404 | `ALARM_NOT_FOUND` | アラームが見つかりません。 |
| 404 | `API_KEY_NOT_FOUND` | API キーが見つかりません。 |
| 404 | `AREA_NOT_FOUND` | エリアが見つかりません。 |
| 404 | `INTERFACE_NOT_FOUND` | インターフェースが見つかりません。 |
| 404 | `LINK_NOT_FOUND` | リンクが見つかりません。 |
| 404 | `MASK_NOT_FOUND` | 障害マスクが見つかりません。 |
| 404 | `NODE_NOT_FOUND` | ノードが見つかりません。 |
| 404 | `NO_PATH` | 2 つのノードをつなぐ経路が見つかりません。 |
| 404 | `ROUTE_NOT_FOUND` | 指定された URL は存在しません。 |
| 404 | `SITE_NOT_FOUND` | 局舎が見つかりません。 |
| 404 | `USER_NOT_FOUND` | 利用者が見つかりません。 |
| 405 | `METHOD_NOT_ALLOWED` | このメソッドは許可されていません。 |
| 409 | `ALARM_ALREADY_CLEARED` | このアラームは既に復旧しています。 |
| 409 | `AREA_HAS_SITES` | 局舎が登録されているエリアは削除できません。 |
| 409 | `CONFLICT` | データが競合しています。 |
| 409 | `DUPLICATE_CODE` | このコードは既に使われています。 |
| 409 | `HOSTNAME_ALREADY_EXISTS` | このホスト名は既に登録されています。 |
| 409 | `INTERFACE_IN_USE` | このインターフェースは別のリンクで使用中です。 |
| 409 | `INTERFACE_NAME_ALREADY_EXISTS` | このノードに同じ名前のインターフェースがあります。 |
| 409 | `LINK_NAME_ALREADY_EXISTS` | このリンク名は既に使われています。 |
| 409 | `MASK_ALREADY_ENDED` | このマスクは既に終了またはキャンセルされています。 |
| 409 | `MGMT_IP_ALREADY_EXISTS` | この管理 IP アドレスは既に使われています。 |
| 409 | `NODE_HAS_LINKS` | リンクがつながっているノードは削除できません。先にリンクを削除してください。 |
| 409 | `SITE_HAS_NODES` | ノードが登録されている局舎は削除できません。 |
| 409 | `USER_EMAIL_ALREADY_EXISTS` | このメールアドレスは既に登録されています。 |
| 412 | `PRECONDITION_FAILED` | 他の人が先に更新しています。最新の内容を取得し直してください。 |
| 413 | `BATCH_TOO_LARGE` | 一度に送れる件数を超えています。 |
| 413 | `REQUEST_TOO_LARGE` | リクエストのサイズが大きすぎます。 |
| 422 | `ALARM_SOURCE_MISMATCH` | このアラーム種別は指定した設備（ノード/リンク）には発生しません。 |
| 422 | `ALARM_TYPE_UNKNOWN` | 未定義のアラーム種別です。 |
| 422 | `INTERFACE_SPEED_TOO_LOW` | 接続中のリンク容量より遅い速度には変更できません。 |
| 422 | `INVALID_TIME_RANGE` | 期間の指定が不正です。 |
| 422 | `LINK_CAPACITY_EXCEEDS_INTERFACE` | リンク容量がインターフェースの速度を超えています。 |
| 422 | `LINK_TYPE_NOT_ALLOWED` | このリンク種別では、指定したノード種別どうしをつなげません。 |
| 422 | `MASK_SCOPE_NOT_FOUND` | マスクの対象設備が存在しません。 |
| 422 | `PASSWORD_POLICY_VIOLATION` | パスワードが要件を満たしていません。 |
| 422 | `VALIDATION_ERROR` | 入力内容に誤りがあります。 |
| 423 | `AUTH_ACCOUNT_LOCKED` | ログイン失敗が続いたため、アカウントが一時的にロックされています。 |
| 428 | `PRECONDITION_REQUIRED` | 更新には If-Match ヘッダー（取得時の ETag）が必要です。 |
| 429 | `RATE_LIMITED` | リクエストが多すぎます。しばらく待ってから再試行してください。 |
| 500 | `INTERNAL_ERROR` | サーバー内部でエラーが発生しました。 |
| 503 | `DB_UNAVAILABLE` | データベースに接続できません。 |
| 503 | `DEPENDENCY_UNAVAILABLE` | 処理がタイムアウトしました。 |

## ステータスコードの使い分け

| ステータス | 意味 | このシステムでの例 |
|---|---|---|
| 200 | 成功（本文あり） | 一覧・詳細・更新。同じアラームの再発報（集約された） |
| 201 | 作成した | ノード登録・アラームの新規発報（`Location` ヘッダーに作ったものの URL） |
| 204 | 成功（本文なし） | 削除 |
| 207 | 一部成功 | 一括登録 `/nodes/bulk`・`/alarms/batch`（1 件ごとの結果を本文に） |
| 304 | 変わっていない | `If-None-Match` の ETag が一致（本文を送らずに済む） |
| 400 | リクエスト内容が不正 | 壊れたカーソル |
| 401 | **誰か分からない** | 未ログイン・トークン期限切れ（画面は自動でトークンを更新して再送） |
| 403 | **誰かは分かるが権限がない** | 閲覧者がノードを登録（`details` に必要な権限） |
| 404 | 存在しない | `NODE_NOT_FOUND` / `NO_PATH` |
| 409 | 今の状態と衝突 | 重複・使用中のインターフェース・リンクが残っているノードの削除 |
| 412 | 版が古い（楽観ロック） | `If-Match` の ETag が最新でない＝誰かが先に更新した |
| 413 | 大きすぎる | 1 回の取り込みが 5000 件を超えた |
| 422 | 形式は正しいが値が不正 | 入力チェック・許可されないリンクの組み合わせ |
| 423 | ロック中 | ログイン失敗の繰り返しでアカウントロック（`Retry-After`） |
| 428 | 条件が必要 | 更新に `If-Match` を付けていない |
| 429 | 回数制限 | レート制限（`Retry-After`） |
| 500 | サーバーのバグ | `INTERNAL_ERROR`（詳細はログだけ。利用者には出さない） |
| 503 | 依存先停止 | DB に接続できない |
