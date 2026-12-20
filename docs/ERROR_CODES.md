# エラーコード一覧

> このファイルは `backend/app/core/errors.py` から生成しています。

全エラーは次の形式で返ります。フロントは `code` で分岐し、`message` を画面に出します。

```json
{
  "error": {
    "code": "TASK_VERSION_CONFLICT",
    "message": "タスクが他のユーザーによって更新されています。再読み込みしてください。",
    "details": [{"current_version": 3, "sent_version": 2}],
    "request_id": "9f1c..."
  }
}
```

| HTTP | code | 意味（message） |
|---|---|---|
| 400 | `BAD_REQUEST` | リクエストが不正です。 |
| 400 | `AUTH_WRONG_CURRENT_PASSWORD` | 現在のパスワードが正しくありません。 |
| 401 | `AUTH_NOT_AUTHENTICATED` | ログインが必要です。 |
| 401 | `AUTH_INVALID_CREDENTIALS` | メールアドレスまたはパスワードが正しくありません。 |
| 401 | `AUTH_TOKEN_EXPIRED` | トークンの有効期限が切れています。 |
| 401 | `AUTH_TOKEN_INVALID` | トークンが無効です。 |
| 401 | `AUTH_REFRESH_TOKEN_MISSING` | リフレッシュトークンがありません。 |
| 401 | `AUTH_REFRESH_TOKEN_REUSED` | トークンの再利用を検知したため、すべてのセッションを無効化しました。再ログインしてください。 |
| 403 | `CSRF_HEADER_MISSING` | 不正なリクエストです（CSRF対策ヘッダーがありません）。 |
| 403 | `AUTH_ACCOUNT_DISABLED` | このアカウントは無効化されています。 |
| 403 | `PERMISSION_DENIED` | この操作を行う権限がありません。 |
| 403 | `ADMIN_REQUIRED` | 管理者権限が必要です。 |
| 403 | `PROJECT_OWNER_REQUIRED` | プロジェクトのオーナー権限が必要です。 |
| 404 | `ROUTE_NOT_FOUND` | 指定された URL は存在しません。 |
| 404 | `USER_NOT_FOUND` | ユーザーが見つかりません。 |
| 404 | `PROJECT_NOT_FOUND` | プロジェクトが見つかりません。 |
| 404 | `TASK_NOT_FOUND` | タスクが見つかりません。 |
| 404 | `COMMENT_NOT_FOUND` | コメントが見つかりません。 |
| 405 | `METHOD_NOT_ALLOWED` | このメソッドは許可されていません。 |
| 409 | `USER_EMAIL_ALREADY_EXISTS` | このメールアドレスは既に登録されています。 |
| 409 | `PROJECT_MEMBER_ALREADY_EXISTS` | 既にプロジェクトのメンバーです。 |
| 409 | `PROJECT_OWNER_CANNOT_LEAVE` | オーナーはプロジェクトから外せません。 |
| 409 | `TASK_VERSION_CONFLICT` | タスクが他のユーザーによって更新されています。再読み込みしてください。 |
| 409 | `CONFLICT` | データが競合しています。 |
| 413 | `REQUEST_TOO_LARGE` | リクエストのサイズが大きすぎます。 |
| 422 | `VALIDATION_ERROR` | 入力内容に誤りがあります。 |
| 422 | `PASSWORD_POLICY_VIOLATION` | パスワードが要件を満たしていません。 |
| 422 | `TASK_ASSIGNEE_NOT_MEMBER` | 担当者はプロジェクトのメンバーである必要があります。 |
| 423 | `AUTH_ACCOUNT_LOCKED` | ログイン失敗が続いたためアカウントが一時的にロックされています。 |
| 429 | `RATE_LIMITED` | リクエストが多すぎます。しばらく待ってから再試行してください。 |
| 500 | `INTERNAL_ERROR` | サーバー内部でエラーが発生しました。 |
| 503 | `DB_UNAVAILABLE` | データベースに接続できません。しばらくしてから再試行してください。 |

## ステータスコードの考え方

| ステータス | 意味 | このアプリでの例 |
|---|---|---|
| 400 Bad Request | リクエストの内容が業務的におかしい | 現在のパスワード違い |
| 401 Unauthorized | **誰か分からない**（未ログイン・トークン不正/期限切れ） | AUTH_TOKEN_EXPIRED |
| 403 Forbidden | **誰かは分かるが権限がない** | ADMIN_REQUIRED |
| 404 Not Found | 存在しない（**または存在を隠したい**） | 部外者がプロジェクトを見る → PROJECT_NOT_FOUND |
| 409 Conflict | 現在の状態と衝突 | メール重複・楽観的ロック |
| 413 Payload Too Large | ボディが大きすぎる | REQUEST_TOO_LARGE |
| 422 Unprocessable Entity | 形式は正しいが値が不正 | VALIDATION_ERROR |
| 423 Locked | リソースがロック中 | AUTH_ACCOUNT_LOCKED |
| 429 Too Many Requests | 回数制限 | RATE_LIMITED（`Retry-After` ヘッダー付き） |
| 500 Internal Server Error | サーバーのバグ（詳細は返さずログへ） | INTERNAL_ERROR |
| 503 Service Unavailable | 依存先（DB）が使えない | DB_UNAVAILABLE |

