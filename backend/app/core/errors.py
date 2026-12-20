"""
エラーコード定義。

HTTP ステータスだけでは原因を区別できないので、「機械向けのエラーコード（文字列）」を必ず返す。
画面（や外部の収集装置）は code を見て分岐し、message はそのまま表示してよい文言にする。

  {"error": {"code": "LINK_TYPE_NOT_ALLOWED", "message": "...", "details": [...], "request_id": "..."}}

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

    # ---- 共通（リクエストの形・HTTP の約束ごと）----
    BAD_REQUEST = ("BAD_REQUEST", 400, "リクエストが不正です。")
    VALIDATION_ERROR = ("VALIDATION_ERROR", 422, "入力内容に誤りがあります。")
    ROUTE_NOT_FOUND = ("ROUTE_NOT_FOUND", 404, "指定された URL は存在しません。")
    METHOD_NOT_ALLOWED = ("METHOD_NOT_ALLOWED", 405, "このメソッドは許可されていません。")
    REQUEST_TOO_LARGE = ("REQUEST_TOO_LARGE", 413, "リクエストのサイズが大きすぎます。")
    RATE_LIMITED = ("RATE_LIMITED", 429, "リクエストが多すぎます。しばらく待ってから再試行してください。")
    CSRF_HEADER_MISSING = ("CSRF_HEADER_MISSING", 403, "不正なリクエストです（CSRF対策ヘッダーがありません）。")
    INVALID_CURSOR = ("INVALID_CURSOR", 400, "ページングのカーソルが不正です。")
    INVALID_TIME_RANGE = ("INVALID_TIME_RANGE", 422, "期間の指定が不正です。")
    PRECONDITION_REQUIRED = ("PRECONDITION_REQUIRED", 428, "更新には If-Match ヘッダー（取得時の ETag）が必要です。")
    PRECONDITION_FAILED = ("PRECONDITION_FAILED", 412, "他の人が先に更新しています。最新の内容を取得し直してください。")
    BATCH_TOO_LARGE = ("BATCH_TOO_LARGE", 413, "一度に送れる件数を超えています。")

    # ---- 認証（あなたは誰？）----
    AUTH_NOT_AUTHENTICATED = ("AUTH_NOT_AUTHENTICATED", 401, "ログインが必要です。")
    AUTH_INVALID_CREDENTIALS = ("AUTH_INVALID_CREDENTIALS", 401, "メールアドレスまたはパスワードが正しくありません。")
    AUTH_TOKEN_EXPIRED = ("AUTH_TOKEN_EXPIRED", 401, "トークンの有効期限が切れています。")
    AUTH_TOKEN_INVALID = ("AUTH_TOKEN_INVALID", 401, "トークンが無効です。")
    AUTH_REFRESH_TOKEN_MISSING = ("AUTH_REFRESH_TOKEN_MISSING", 401, "リフレッシュトークンがありません。")
    AUTH_REFRESH_TOKEN_REUSED = ("AUTH_REFRESH_TOKEN_REUSED", 401, "トークンの再利用を検知したため、セッションを無効化しました。")
    AUTH_ACCOUNT_LOCKED = ("AUTH_ACCOUNT_LOCKED", 423, "ログイン失敗が続いたため、アカウントが一時的にロックされています。")
    AUTH_ACCOUNT_DISABLED = ("AUTH_ACCOUNT_DISABLED", 403, "このアカウントは無効化されています。")
    AUTH_WRONG_CURRENT_PASSWORD = ("AUTH_WRONG_CURRENT_PASSWORD", 400, "現在のパスワードが正しくありません。")
    AUTH_API_KEY_INVALID = ("AUTH_API_KEY_INVALID", 401, "API キーが無効です。")
    PASSWORD_POLICY_VIOLATION = ("PASSWORD_POLICY_VIOLATION", 422, "パスワードが要件を満たしていません。")

    # ---- 認可（それをしてよい？）----
    PERMISSION_DENIED = ("PERMISSION_DENIED", 403, "この操作を行う権限がありません。")

    # ---- 見つからない ----
    USER_NOT_FOUND = ("USER_NOT_FOUND", 404, "利用者が見つかりません。")
    AREA_NOT_FOUND = ("AREA_NOT_FOUND", 404, "エリアが見つかりません。")
    SITE_NOT_FOUND = ("SITE_NOT_FOUND", 404, "局舎が見つかりません。")
    NODE_NOT_FOUND = ("NODE_NOT_FOUND", 404, "ノードが見つかりません。")
    INTERFACE_NOT_FOUND = ("INTERFACE_NOT_FOUND", 404, "インターフェースが見つかりません。")
    LINK_NOT_FOUND = ("LINK_NOT_FOUND", 404, "リンクが見つかりません。")
    ALARM_NOT_FOUND = ("ALARM_NOT_FOUND", 404, "アラームが見つかりません。")
    MASK_NOT_FOUND = ("MASK_NOT_FOUND", 404, "障害マスクが見つかりません。")
    API_KEY_NOT_FOUND = ("API_KEY_NOT_FOUND", 404, "API キーが見つかりません。")
    NO_PATH = ("NO_PATH", 404, "2 つのノードをつなぐ経路が見つかりません。")

    # ---- 状態の衝突（409）----
    CONFLICT = ("CONFLICT", 409, "データが競合しています。")
    DUPLICATE_CODE = ("DUPLICATE_CODE", 409, "このコードは既に使われています。")
    USER_EMAIL_ALREADY_EXISTS = ("USER_EMAIL_ALREADY_EXISTS", 409, "このメールアドレスは既に登録されています。")
    HOSTNAME_ALREADY_EXISTS = ("HOSTNAME_ALREADY_EXISTS", 409, "このホスト名は既に登録されています。")
    MGMT_IP_ALREADY_EXISTS = ("MGMT_IP_ALREADY_EXISTS", 409, "この管理 IP アドレスは既に使われています。")
    INTERFACE_NAME_ALREADY_EXISTS = ("INTERFACE_NAME_ALREADY_EXISTS", 409, "このノードに同じ名前のインターフェースがあります。")
    INTERFACE_IN_USE = ("INTERFACE_IN_USE", 409, "このインターフェースは別のリンクで使用中です。")
    LINK_NAME_ALREADY_EXISTS = ("LINK_NAME_ALREADY_EXISTS", 409, "このリンク名は既に使われています。")
    AREA_HAS_SITES = ("AREA_HAS_SITES", 409, "局舎が登録されているエリアは削除できません。")
    SITE_HAS_NODES = ("SITE_HAS_NODES", 409, "ノードが登録されている局舎は削除できません。")
    NODE_HAS_LINKS = ("NODE_HAS_LINKS", 409, "リンクがつながっているノードは削除できません。先にリンクを削除してください。")
    ALARM_ALREADY_CLEARED = ("ALARM_ALREADY_CLEARED", 409, "このアラームは既に復旧しています。")
    MASK_ALREADY_ENDED = ("MASK_ALREADY_ENDED", 409, "このマスクは既に終了またはキャンセルされています。")

    # ---- 業務ルール違反（422）----
    LINK_TYPE_NOT_ALLOWED = ("LINK_TYPE_NOT_ALLOWED", 422, "このリンク種別では、指定したノード種別どうしをつなげません。")
    LINK_CAPACITY_EXCEEDS_INTERFACE = ("LINK_CAPACITY_EXCEEDS_INTERFACE", 422, "リンク容量がインターフェースの速度を超えています。")
    ALARM_TYPE_UNKNOWN = ("ALARM_TYPE_UNKNOWN", 422, "未定義のアラーム種別です。")
    ALARM_SOURCE_MISMATCH = ("ALARM_SOURCE_MISMATCH", 422, "このアラーム種別は指定した設備（ノード/リンク）には発生しません。")
    MASK_SCOPE_NOT_FOUND = ("MASK_SCOPE_NOT_FOUND", 422, "マスクの対象設備が存在しません。")
    INTERFACE_SPEED_TOO_LOW = ("INTERFACE_SPEED_TOO_LOW", 422, "接続中のリンク容量より遅い速度には変更できません。")

    # ---- サーバー ----
    INTERNAL_ERROR = ("INTERNAL_ERROR", 500, "サーバー内部でエラーが発生しました。")
    DB_UNAVAILABLE = ("DB_UNAVAILABLE", 503, "データベースに接続できません。")
    DEPENDENCY_UNAVAILABLE = ("DEPENDENCY_UNAVAILABLE", 503, "処理がタイムアウトしました。")


class AppError(Exception):
    """サービス層が投げる例外。HTTP を知らない層でも使えるよう HTTPException ではなくこれを使う。"""

    def __init__(self, code: ErrorCode, message: str | None = None, details: list[dict[str, Any]] | None = None,
                 headers: dict[str, str] | None = None) -> None:
        self.code = code
        self.status_code: int = code.status  # type: ignore[attr-defined]
        self.message = message or code.default_message  # type: ignore[attr-defined]
        self.details = details
        self.headers = headers
        super().__init__(self.message)
