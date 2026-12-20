"""
外部 HTTP 呼び出し用クライアント（httpx）。

- タイムアウトを必ず設定する（外部サービスが固まると、こちらのワーカーも永遠に待ってしまう）
- リダイレクトは追わない（Webhook 送信で社内アドレスへリダイレクトされる SSRF 対策）
- テストでは factory を差し替えて、実際のネットワークに出ない
"""
from collections.abc import Callable

import httpx

_factory: Callable[[], httpx.AsyncClient] = lambda: httpx.AsyncClient(  # noqa: E731
    timeout=httpx.Timeout(10.0, connect=3.0), follow_redirects=False,
    headers={"User-Agent": "Marketplace-Webhooks/1.0"},
)


def http_client() -> httpx.AsyncClient:
    return _factory()


def set_http_client_factory(factory: Callable[[], httpx.AsyncClient]) -> None:
    global _factory
    _factory = factory
