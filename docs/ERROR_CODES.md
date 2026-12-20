# エラーコード一覧

> `backend/app/core/errors.py` から自動生成（`python -m scripts.gen_docs`）。

すべてのエラーは同じ形で返ります。フロントは `code` で分岐し、`message` を画面に出します。

```json
{"error": {"code": "INSUFFICIENT_STOCK", "message": "在庫が不足しています。",
           "details": [{"variant_id": 3, "requested": 2, "available": 0}], "request_id": "9f1c..."}}
```

| HTTP | code | message |
|---|---|---|
| 400 | `AUTH_OAUTH_FAILED` | 外部サービスでのログインに失敗しました。 |
| 400 | `AUTH_OAUTH_STATE_INVALID` | 外部ログインの状態が不正です。最初からやり直してください。 |
| 400 | `AUTH_ONE_TIME_TOKEN_INVALID` | リンクが無効か、有効期限が切れています。 |
| 400 | `AUTH_PASSWORD_NOT_SET` | このアカウントにはパスワードが設定されていません。 |
| 400 | `AUTH_WRONG_CURRENT_PASSWORD` | 現在のパスワードが正しくありません。 |
| 400 | `BAD_REQUEST` | リクエストが不正です。 |
| 400 | `IDEMPOTENCY_KEY_REQUIRED` | Idempotency-Key ヘッダーが必要です。 |
| 400 | `INVALID_CURSOR` | ページングのカーソルが不正です。 |
| 400 | `WEBHOOK_SIGNATURE_INVALID` | Webhook の署名が不正です。 |
| 401 | `AUTH_API_KEY_INVALID` | API キーが無効です。 |
| 401 | `AUTH_INVALID_CREDENTIALS` | メールアドレスまたはパスワードが正しくありません。 |
| 401 | `AUTH_MFA_INVALID_CODE` | 認証コードが正しくありません。 |
| 401 | `AUTH_NOT_AUTHENTICATED` | ログインが必要です。 |
| 401 | `AUTH_REFRESH_TOKEN_MISSING` | リフレッシュトークンがありません。 |
| 401 | `AUTH_REFRESH_TOKEN_REUSED` | トークンの再利用を検知したため、セッションを無効化しました。再ログインしてください。 |
| 401 | `AUTH_TOKEN_EXPIRED` | トークンの有効期限が切れています。 |
| 401 | `AUTH_TOKEN_INVALID` | トークンが無効です。 |
| 403 | `ADMIN_REQUIRED` | 管理者権限が必要です。 |
| 403 | `API_KEY_SCOPE_DENIED` | この API キーには必要な権限(scope)がありません。 |
| 403 | `AUTH_ACCOUNT_SUSPENDED` | このアカウントは停止されています。 |
| 403 | `AUTH_EMAIL_NOT_VERIFIED` | メールアドレスの確認が完了していません。 |
| 403 | `CSRF_HEADER_MISSING` | 不正なリクエストです（CSRF対策ヘッダーがありません）。 |
| 403 | `FEATURE_DISABLED` | この機能は現在無効になっています。 |
| 403 | `PERMISSION_DENIED` | この操作を行う権限がありません。 |
| 403 | `REVIEW_NOT_ALLOWED` | 購入済み（配送完了）の商品のみレビューできます。 |
| 403 | `SHOP_PERMISSION_DENIED` | このショップでこの操作を行う権限がありません。 |
| 404 | `ADDRESS_NOT_FOUND` | 住所が見つかりません。 |
| 404 | `API_KEY_NOT_FOUND` | API キーが見つかりません。 |
| 404 | `CATEGORY_NOT_FOUND` | カテゴリが見つかりません。 |
| 404 | `CHECKOUT_NOT_FOUND` | チェックアウトが見つかりません。 |
| 404 | `COUPON_NOT_FOUND` | クーポンが見つかりません。 |
| 404 | `NOTIFICATION_NOT_FOUND` | 通知が見つかりません。 |
| 404 | `ORDER_NOT_FOUND` | 注文が見つかりません。 |
| 404 | `PAYMENT_NOT_FOUND` | 決済情報が見つかりません。 |
| 404 | `PRODUCT_NOT_FOUND` | 商品が見つかりません。 |
| 404 | `REVIEW_NOT_FOUND` | レビューが見つかりません。 |
| 404 | `ROUTE_NOT_FOUND` | 指定された URL は存在しません。 |
| 404 | `SHOP_NOT_FOUND` | ショップが見つかりません。 |
| 404 | `USER_NOT_FOUND` | ユーザーが見つかりません。 |
| 404 | `VARIANT_NOT_FOUND` | 商品バリエーションが見つかりません。 |
| 404 | `WEBHOOK_NOT_FOUND` | Webhook が見つかりません。 |
| 405 | `METHOD_NOT_ALLOWED` | このメソッドは許可されていません。 |
| 409 | `AUTH_MFA_ALREADY_ENABLED` | 2段階認証は既に有効です。 |
| 409 | `AUTH_MFA_NOT_ENABLED` | 2段階認証が有効になっていません。 |
| 409 | `AUTH_MFA_SETUP_REQUIRED` | 先に2段階認証のセットアップを開始してください。 |
| 409 | `CART_EMPTY` | カートが空です。 |
| 409 | `CHECKOUT_NOT_PAYABLE` | このチェックアウトは支払いできない状態です。 |
| 409 | `CONFLICT` | データが競合しています。 |
| 409 | `COUPON_CODE_ALREADY_EXISTS` | このクーポンコードは既に使われています。 |
| 409 | `IDEMPOTENCY_KEY_IN_PROGRESS` | 同じリクエストを処理中です。 |
| 409 | `INSUFFICIENT_STOCK` | 在庫が不足しています。 |
| 409 | `INVENTORY_NEGATIVE` | 在庫数をマイナス、または確保済み数未満にはできません。 |
| 409 | `ORDER_INVALID_TRANSITION` | 現在の注文状態ではこの操作はできません。 |
| 409 | `PRODUCT_NOT_PURCHASABLE` | この商品は現在購入できません。 |
| 409 | `PRODUCT_VERSION_CONFLICT` | 商品が他のユーザーによって更新されています。再読み込みしてください。 |
| 409 | `REVIEW_ALREADY_EXISTS` | この商品には既にレビューを投稿しています。 |
| 409 | `SHOP_MEMBER_ALREADY_EXISTS` | 既にショップのメンバーです。 |
| 409 | `SHOP_NOT_ACTIVE` | ショップが公開されていません（審査中または停止中）。 |
| 409 | `SHOP_OWNER_IMMUTABLE` | オーナーの権限は変更・削除できません。 |
| 409 | `SHOP_SLUG_ALREADY_EXISTS` | このショップ URL は既に使われています。 |
| 409 | `SKU_ALREADY_EXISTS` | この SKU は既に使われています。 |
| 409 | `USER_EMAIL_ALREADY_EXISTS` | このメールアドレスは既に登録されています。 |
| 412 | `PRECONDITION_FAILED` | データが更新されています。再読み込みしてください。 |
| 413 | `REQUEST_TOO_LARGE` | リクエストのサイズが大きすぎます。 |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | このファイル形式には対応していません。 |
| 422 | `COUPON_INVALID` | このクーポンは使用できません。 |
| 422 | `IDEMPOTENCY_KEY_MISMATCH` | 同じ Idempotency-Key で異なる内容のリクエストが送られました。 |
| 422 | `PASSWORD_POLICY_VIOLATION` | パスワードが要件を満たしていません。 |
| 422 | `VALIDATION_ERROR` | 入力内容に誤りがあります。 |
| 422 | `WEBHOOK_URL_NOT_ALLOWED` | この URL は Webhook の送信先に指定できません。 |
| 423 | `AUTH_ACCOUNT_LOCKED` | ログイン失敗が続いたため、アカウントが一時的にロックされています。 |
| 429 | `RATE_LIMITED` | リクエストが多すぎます。しばらく待ってから再試行してください。 |
| 500 | `INTERNAL_ERROR` | サーバー内部でエラーが発生しました。 |
| 503 | `DB_UNAVAILABLE` | データベースに接続できません。 |
| 503 | `DEPENDENCY_UNAVAILABLE` | 外部サービスに接続できません。 |
| 503 | `MAINTENANCE_MODE` | メンテナンス中のため、現在この操作はできません。 |

## ステータスコードの使い分け

| ステータス | 意味 | 例 |
|---|---|---|
| 400 | リクエスト内容が業務的に不正 | 署名が不正な Webhook |
| 401 | **誰か分からない**（未ログイン・トークン期限切れ） | `AUTH_TOKEN_EXPIRED` → フロントが自動リフレッシュ |
| 403 | **誰かは分かるが権限がない** | `SHOP_PERMISSION_DENIED`（details に必要な権限） |
| 404 | 存在しない／**存在を隠したい** | 他ショップの注文 → `ORDER_NOT_FOUND` |
| 409 | 現在の状態と衝突 | 在庫不足・楽観的ロック・状態遷移違反 |
| 412 / 304 | 条件付きリクエスト | ETag が一致 → 304 |
| 413 / 415 | サイズ超過 / 形式未対応 | 画像アップロード |
| 422 | 形式は正しいが値が不正 | バリデーション・クーポン条件 |
| 423 | ロック中 | ログイン失敗でアカウントロック（`Retry-After`） |
| 429 | 回数制限 | レート制限（`Retry-After`） |
| 500 | サーバーのバグ（詳細はログのみ） | `INTERNAL_ERROR` |
| 503 | 依存先停止・メンテナンス | `DB_UNAVAILABLE` / `MAINTENANCE_MODE` |
