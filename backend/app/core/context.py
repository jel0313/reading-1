"""
リクエストごとの値（request_id 等）を保持する contextvars。

async では 1 スレッドで複数リクエストが同時進行するので、グローバル変数は使えない。
contextvars は「今処理中のタスク専用の変数」を作る仕組み。
"""
from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
route_var: ContextVar[str] = ContextVar("route", default="-")


def get_request_id() -> str:
    return request_id_var.get()
