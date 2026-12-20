"""
エラーコードとアプリ例外の定義。

【学習ポイント】
- HTTP ステータスだけだと「401 だけど、パスワード違い？トークン期限切れ？」が区別できない。
  そこで「機械が判定するためのエラーコード（文字列）」と「人が読むメッセージ」を分けて返す。
- フロントエンドは code を見て分岐する（例: AUTH_TOKEN_EXPIRED ならリフレッシュを試みる）。
- メッセージはユーザーに見せても安全な文言だけにする（SQL やスタックトレースは絶対に返さない）。

レスポンス形式（全エラー共通）:
{
  "error": {
    "code": "TASK_VERSION_CONFLICT",
    "message": "タスクが他のユーザーによって更新されています。再読み込みしてください。",
    "details": [...],          # 任意。バリデーションエラーの項目など
    "request_id": "c0ffee..."  # ログと突き合わせるための ID
  }
}
"""
from enum import Enum
from typing import Any


class ErrorCode(str, Enum):
    """
    (HTTP ステータス, デフォルトメッセージ) をセットで持つエラーコード。
    命名規則: <領域>_<内容>
    """

    def __new__(cls, code: str, status: int, message: str) -> "ErrorCode":
        obj = str.__new__(cls, code)
        obj._value_ = code
        obj.status = status  # type: ignore[attr-defined]
        obj.default_message = message  # type: ignore[attr-defined]
        return obj

    # --- 400 系: リクエストが不正 ---
    BAD_REQUEST = ("BAD_REQUEST", 400, "リクエストが不正です。")
    VALIDATION_ERROR = ("VALIDATION_ERROR", 422, "入力内容に誤りがあります。")
    PASSWORD_POLICY_VIOLATION = (
        "PASSWORD_POLICY_VIOLATION",
        422,
        "パスワードが要件を満たしていません。",
    )
    CSRF_HEADER_MISSING = ("CSRF_HEADER_MISSING", 403, "不正なリクエストです（CSRF対策ヘッダーがありません）。")
    REQUEST_TOO_LARGE = ("REQUEST_TOO_LARGE", 413, "リクエストのサイズが大きすぎます。")
    METHOD_NOT_ALLOWED = ("METHOD_NOT_ALLOWED", 405, "このメソッドは許可されていません。")
    ROUTE_NOT_FOUND = ("ROUTE_NOT_FOUND", 404, "指定された URL は存在しません。")
    RATE_LIMITED = ("RATE_LIMITED", 429, "リクエストが多すぎます。しばらく待ってから再試行してください。")

    # --- 認証（401: あなたは誰？が分からない）---
    AUTH_NOT_AUTHENTICATED = ("AUTH_NOT_AUTHENTICATED", 401, "ログインが必要です。")
    AUTH_INVALID_CREDENTIALS = (
        "AUTH_INVALID_CREDENTIALS",
        401,
        "メールアドレスまたはパスワードが正しくありません。",
    )
    AUTH_TOKEN_EXPIRED = ("AUTH_TOKEN_EXPIRED", 401, "トークンの有効期限が切れています。")
    AUTH_TOKEN_INVALID = ("AUTH_TOKEN_INVALID", 401, "トークンが無効です。")
    AUTH_REFRESH_TOKEN_MISSING = ("AUTH_REFRESH_TOKEN_MISSING", 401, "リフレッシュトークンがありません。")
    AUTH_REFRESH_TOKEN_REUSED = (
        "AUTH_REFRESH_TOKEN_REUSED",
        401,
        "トークンの再利用を検知したため、すべてのセッションを無効化しました。再ログインしてください。",
    )
    AUTH_ACCOUNT_LOCKED = (
        "AUTH_ACCOUNT_LOCKED",
        423,
        "ログイン失敗が続いたためアカウントが一時的にロックされています。",
    )
    AUTH_ACCOUNT_DISABLED = ("AUTH_ACCOUNT_DISABLED", 403, "このアカウントは無効化されています。")
    AUTH_WRONG_CURRENT_PASSWORD = ("AUTH_WRONG_CURRENT_PASSWORD", 400, "現在のパスワードが正しくありません。")

    # --- 認可（403: 誰かは分かったが、権限がない）---
    PERMISSION_DENIED = ("PERMISSION_DENIED", 403, "この操作を行う権限がありません。")
    ADMIN_REQUIRED = ("ADMIN_REQUIRED", 403, "管理者権限が必要です。")
    PROJECT_OWNER_REQUIRED = ("PROJECT_OWNER_REQUIRED", 403, "プロジェクトのオーナー権限が必要です。")

    # --- 404: リソースがない ---
    USER_NOT_FOUND = ("USER_NOT_FOUND", 404, "ユーザーが見つかりません。")
    PROJECT_NOT_FOUND = ("PROJECT_NOT_FOUND", 404, "プロジェクトが見つかりません。")
    TASK_NOT_FOUND = ("TASK_NOT_FOUND", 404, "タスクが見つかりません。")
    COMMENT_NOT_FOUND = ("COMMENT_NOT_FOUND", 404, "コメントが見つかりません。")

    # --- 409: 状態の衝突 ---
    USER_EMAIL_ALREADY_EXISTS = ("USER_EMAIL_ALREADY_EXISTS", 409, "このメールアドレスは既に登録されています。")
    PROJECT_MEMBER_ALREADY_EXISTS = ("PROJECT_MEMBER_ALREADY_EXISTS", 409, "既にプロジェクトのメンバーです。")
    PROJECT_OWNER_CANNOT_LEAVE = ("PROJECT_OWNER_CANNOT_LEAVE", 409, "オーナーはプロジェクトから外せません。")
    TASK_VERSION_CONFLICT = (
        "TASK_VERSION_CONFLICT",
        409,
        "タスクが他のユーザーによって更新されています。再読み込みしてください。",
    )
    TASK_ASSIGNEE_NOT_MEMBER = ("TASK_ASSIGNEE_NOT_MEMBER", 422, "担当者はプロジェクトのメンバーである必要があります。")
    CONFLICT = ("CONFLICT", 409, "データが競合しています。")

    # --- 500 系: サーバー側の問題 ---
    INTERNAL_ERROR = ("INTERNAL_ERROR", 500, "サーバー内部でエラーが発生しました。")
    DB_UNAVAILABLE = ("DB_UNAVAILABLE", 503, "データベースに接続できません。しばらくしてから再試行してください。")


class AppError(Exception):
    """
    アプリケーションで意図的に投げる例外の基底クラス。
    サービス層・リポジトリ層は HTTP を知らなくてよいように、HTTPException ではなくこれを投げる。
    → main.py の例外ハンドラが JSON レスポンスに変換する。
    """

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
