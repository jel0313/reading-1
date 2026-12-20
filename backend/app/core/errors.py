"""
エラーコード定義。

【設計】
- HTTP ステータスだけでは原因を区別できないので「機械向けのエラーコード（文字列）」を返す。
- フロントは code で分岐する。message はユーザーに見せて安全な文言だけにする。
- サービス層は HTTP を知らないので HTTPException ではなく AppError を投げる。

レスポンス（全エラー共通）:
{"error": {"code": "...", "message": "...", "details": [...], "request_id": "..."}}

一覧は docs/ERROR_CODES.md（このファイルから自動生成）。
"""
from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    def __new__(cls, code: str, status: int, message: str) -> "ErrorCode":
        obj = str.__new__(cls, code)
        obj._value_ = code
        obj.status = status  # type: ignore[attr-defined]
        obj.default_message = message  # type: ignore[attr-defined]
        return obj

    # ---- 共通 ----
    BAD_REQUEST = ("BAD_REQUEST", 400, "リクエストが不正です。")
    VALIDATION_ERROR = ("VALIDATION_ERROR", 422, "入力内容に誤りがあります。")
    ROUTE_NOT_FOUND = ("ROUTE_NOT_FOUND", 404, "指定された URL は存在しません。")
    METHOD_NOT_ALLOWED = ("METHOD_NOT_ALLOWED", 405, "このメソッドは許可されていません。")
    REQUEST_TOO_LARGE = ("REQUEST_TOO_LARGE", 413, "リクエストのサイズが大きすぎます。")
    UNSUPPORTED_MEDIA_TYPE = ("UNSUPPORTED_MEDIA_TYPE", 415, "このファイル形式には対応していません。")
    RATE_LIMITED = ("RATE_LIMITED", 429, "リクエストが多すぎます。しばらく待ってから再試行してください。")
    CSRF_HEADER_MISSING = ("CSRF_HEADER_MISSING", 403, "不正なリクエストです（CSRF対策ヘッダーがありません）。")
    MAINTENANCE_MODE = ("MAINTENANCE_MODE", 503, "メンテナンス中のため、現在この操作はできません。")
    FEATURE_DISABLED = ("FEATURE_DISABLED", 403, "この機能は現在無効になっています。")
    INVALID_CURSOR = ("INVALID_CURSOR", 400, "ページングのカーソルが不正です。")
    PRECONDITION_FAILED = ("PRECONDITION_FAILED", 412, "データが更新されています。再読み込みしてください。")

    # ---- 冪等性 ----
    IDEMPOTENCY_KEY_REQUIRED = ("IDEMPOTENCY_KEY_REQUIRED", 400, "Idempotency-Key ヘッダーが必要です。")
    IDEMPOTENCY_KEY_IN_PROGRESS = ("IDEMPOTENCY_KEY_IN_PROGRESS", 409, "同じリクエストを処理中です。")
    IDEMPOTENCY_KEY_MISMATCH = (
        "IDEMPOTENCY_KEY_MISMATCH", 422, "同じ Idempotency-Key で異なる内容のリクエストが送られました。"
    )

    # ---- 認証 ----
    AUTH_NOT_AUTHENTICATED = ("AUTH_NOT_AUTHENTICATED", 401, "ログインが必要です。")
    AUTH_INVALID_CREDENTIALS = ("AUTH_INVALID_CREDENTIALS", 401, "メールアドレスまたはパスワードが正しくありません。")
    AUTH_TOKEN_EXPIRED = ("AUTH_TOKEN_EXPIRED", 401, "トークンの有効期限が切れています。")
    AUTH_TOKEN_INVALID = ("AUTH_TOKEN_INVALID", 401, "トークンが無効です。")
    AUTH_REFRESH_TOKEN_MISSING = ("AUTH_REFRESH_TOKEN_MISSING", 401, "リフレッシュトークンがありません。")
    AUTH_REFRESH_TOKEN_REUSED = (
        "AUTH_REFRESH_TOKEN_REUSED", 401, "トークンの再利用を検知したため、セッションを無効化しました。再ログインしてください。"
    )
    AUTH_ACCOUNT_LOCKED = ("AUTH_ACCOUNT_LOCKED", 423, "ログイン失敗が続いたため、アカウントが一時的にロックされています。")
    AUTH_ACCOUNT_SUSPENDED = ("AUTH_ACCOUNT_SUSPENDED", 403, "このアカウントは停止されています。")
    AUTH_EMAIL_NOT_VERIFIED = ("AUTH_EMAIL_NOT_VERIFIED", 403, "メールアドレスの確認が完了していません。")
    AUTH_WRONG_CURRENT_PASSWORD = ("AUTH_WRONG_CURRENT_PASSWORD", 400, "現在のパスワードが正しくありません。")
    AUTH_ONE_TIME_TOKEN_INVALID = ("AUTH_ONE_TIME_TOKEN_INVALID", 400, "リンクが無効か、有効期限が切れています。")
    AUTH_MFA_INVALID_CODE = ("AUTH_MFA_INVALID_CODE", 401, "認証コードが正しくありません。")
    AUTH_MFA_ALREADY_ENABLED = ("AUTH_MFA_ALREADY_ENABLED", 409, "2段階認証は既に有効です。")
    AUTH_MFA_NOT_ENABLED = ("AUTH_MFA_NOT_ENABLED", 409, "2段階認証が有効になっていません。")
    AUTH_MFA_SETUP_REQUIRED = ("AUTH_MFA_SETUP_REQUIRED", 409, "先に2段階認証のセットアップを開始してください。")
    AUTH_OAUTH_STATE_INVALID = ("AUTH_OAUTH_STATE_INVALID", 400, "外部ログインの状態が不正です。最初からやり直してください。")
    AUTH_OAUTH_FAILED = ("AUTH_OAUTH_FAILED", 400, "外部サービスでのログインに失敗しました。")
    AUTH_API_KEY_INVALID = ("AUTH_API_KEY_INVALID", 401, "API キーが無効です。")
    AUTH_PASSWORD_NOT_SET = ("AUTH_PASSWORD_NOT_SET", 400, "このアカウントにはパスワードが設定されていません。")
    PASSWORD_POLICY_VIOLATION = ("PASSWORD_POLICY_VIOLATION", 422, "パスワードが要件を満たしていません。")

    # ---- 認可 ----
    PERMISSION_DENIED = ("PERMISSION_DENIED", 403, "この操作を行う権限がありません。")
    ADMIN_REQUIRED = ("ADMIN_REQUIRED", 403, "管理者権限が必要です。")
    SHOP_PERMISSION_DENIED = ("SHOP_PERMISSION_DENIED", 403, "このショップでこの操作を行う権限がありません。")
    API_KEY_SCOPE_DENIED = ("API_KEY_SCOPE_DENIED", 403, "この API キーには必要な権限(scope)がありません。")

    # ---- リソース ----
    USER_NOT_FOUND = ("USER_NOT_FOUND", 404, "ユーザーが見つかりません。")
    SHOP_NOT_FOUND = ("SHOP_NOT_FOUND", 404, "ショップが見つかりません。")
    PRODUCT_NOT_FOUND = ("PRODUCT_NOT_FOUND", 404, "商品が見つかりません。")
    VARIANT_NOT_FOUND = ("VARIANT_NOT_FOUND", 404, "商品バリエーションが見つかりません。")
    CATEGORY_NOT_FOUND = ("CATEGORY_NOT_FOUND", 404, "カテゴリが見つかりません。")
    ADDRESS_NOT_FOUND = ("ADDRESS_NOT_FOUND", 404, "住所が見つかりません。")
    COUPON_NOT_FOUND = ("COUPON_NOT_FOUND", 404, "クーポンが見つかりません。")
    ORDER_NOT_FOUND = ("ORDER_NOT_FOUND", 404, "注文が見つかりません。")
    CHECKOUT_NOT_FOUND = ("CHECKOUT_NOT_FOUND", 404, "チェックアウトが見つかりません。")
    PAYMENT_NOT_FOUND = ("PAYMENT_NOT_FOUND", 404, "決済情報が見つかりません。")
    REVIEW_NOT_FOUND = ("REVIEW_NOT_FOUND", 404, "レビューが見つかりません。")
    WEBHOOK_NOT_FOUND = ("WEBHOOK_NOT_FOUND", 404, "Webhook が見つかりません。")
    API_KEY_NOT_FOUND = ("API_KEY_NOT_FOUND", 404, "API キーが見つかりません。")
    NOTIFICATION_NOT_FOUND = ("NOTIFICATION_NOT_FOUND", 404, "通知が見つかりません。")

    # ---- 状態の衝突 ----
    CONFLICT = ("CONFLICT", 409, "データが競合しています。")
    USER_EMAIL_ALREADY_EXISTS = ("USER_EMAIL_ALREADY_EXISTS", 409, "このメールアドレスは既に登録されています。")
    SHOP_SLUG_ALREADY_EXISTS = ("SHOP_SLUG_ALREADY_EXISTS", 409, "このショップ URL は既に使われています。")
    SHOP_NOT_ACTIVE = ("SHOP_NOT_ACTIVE", 409, "ショップが公開されていません（審査中または停止中）。")
    SHOP_MEMBER_ALREADY_EXISTS = ("SHOP_MEMBER_ALREADY_EXISTS", 409, "既にショップのメンバーです。")
    SHOP_OWNER_IMMUTABLE = ("SHOP_OWNER_IMMUTABLE", 409, "オーナーの権限は変更・削除できません。")
    SKU_ALREADY_EXISTS = ("SKU_ALREADY_EXISTS", 409, "この SKU は既に使われています。")
    COUPON_CODE_ALREADY_EXISTS = ("COUPON_CODE_ALREADY_EXISTS", 409, "このクーポンコードは既に使われています。")
    PRODUCT_VERSION_CONFLICT = ("PRODUCT_VERSION_CONFLICT", 409, "商品が他のユーザーによって更新されています。再読み込みしてください。")
    PRODUCT_NOT_PURCHASABLE = ("PRODUCT_NOT_PURCHASABLE", 409, "この商品は現在購入できません。")
    INSUFFICIENT_STOCK = ("INSUFFICIENT_STOCK", 409, "在庫が不足しています。")
    INVENTORY_NEGATIVE = ("INVENTORY_NEGATIVE", 409, "在庫数をマイナス、または確保済み数未満にはできません。")
    CART_EMPTY = ("CART_EMPTY", 409, "カートが空です。")
    COUPON_INVALID = ("COUPON_INVALID", 422, "このクーポンは使用できません。")
    ORDER_INVALID_TRANSITION = ("ORDER_INVALID_TRANSITION", 409, "現在の注文状態ではこの操作はできません。")
    CHECKOUT_NOT_PAYABLE = ("CHECKOUT_NOT_PAYABLE", 409, "このチェックアウトは支払いできない状態です。")
    REVIEW_NOT_ALLOWED = ("REVIEW_NOT_ALLOWED", 403, "購入済み（配送完了）の商品のみレビューできます。")
    REVIEW_ALREADY_EXISTS = ("REVIEW_ALREADY_EXISTS", 409, "この商品には既にレビューを投稿しています。")
    WEBHOOK_URL_NOT_ALLOWED = ("WEBHOOK_URL_NOT_ALLOWED", 422, "この URL は Webhook の送信先に指定できません。")
    WEBHOOK_SIGNATURE_INVALID = ("WEBHOOK_SIGNATURE_INVALID", 400, "Webhook の署名が不正です。")

    # ---- サーバー ----
    INTERNAL_ERROR = ("INTERNAL_ERROR", 500, "サーバー内部でエラーが発生しました。")
    DB_UNAVAILABLE = ("DB_UNAVAILABLE", 503, "データベースに接続できません。")
    DEPENDENCY_UNAVAILABLE = ("DEPENDENCY_UNAVAILABLE", 503, "外部サービスに接続できません。")


class AppError(Exception):
    def __init__(
        self,
        code: ErrorCode,
        message: str | None = None,
        details: list[dict[str, Any]] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.code = code
        self.status_code: int = code.status  # type: ignore[attr-defined]
        self.message = message or code.default_message  # type: ignore[attr-defined]
        self.details = details
        self.headers = headers
        super().__init__(self.message)
