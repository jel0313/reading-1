"""
リクエストボディのサイズ制限（純粋な ASGI ミドルウェアの例）。

【学習ポイント】
- 巨大なボディを送りつけてメモリを使い果たさせる DoS 攻撃への対策。
- Content-Length ヘッダーは嘘をつけるし、chunked 転送では付かないこともある。
  だから「ヘッダーでの事前チェック」＋「実際に受信したバイト数のカウント」の両方を行う。
- BaseHTTPMiddleware より低レベルな ASGI の書き方（scope / receive / send）の例でもある。
  本番では nginx 等の前段（client_max_body_size）でも制限するのが普通。
"""
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import ErrorCode
from app.core.exception_handlers import error_json


class _TooLarge(Exception):
    pass


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int, upload_max_bytes: int | None = None,
                 upload_path_suffixes: tuple[str, ...] = ("/images",)) -> None:
        self.app = app
        self.default_max = max_bytes
        # 画像アップロードなど一部のパスだけ上限を大きくする
        self.upload_max = upload_max_bytes or max_bytes
        self.upload_suffixes = upload_path_suffixes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        max_bytes = self.upload_max if scope["path"].endswith(self.upload_suffixes) else self.default_max
        headers = dict(scope.get("headers") or [])
        content_length = headers.get(b"content-length")
        if content_length is not None and content_length.isdigit() and int(content_length) > max_bytes:
            await error_json(ErrorCode.REQUEST_TOO_LARGE)(scope, receive, send)
            return

        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_bytes:
                    raise _TooLarge()
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            if not response_started:
                await error_json(ErrorCode.REQUEST_TOO_LARGE)(scope, receive, send)
