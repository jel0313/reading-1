"""
リクエストごとの値（リクエスト ID）を保持する contextvars。

【学習ポイント】
- async では 1 スレッドで複数リクエストが同時に進むので、グローバル変数は使えない。
- contextvars は「今処理中のリクエスト（タスク）専用の変数」を作れる仕組み。
- これでログ出力やエラーレスポンスから、引数で渡さなくても request_id を参照できる。
"""
from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


def get_request_id() -> str:
    return request_id_var.get()
