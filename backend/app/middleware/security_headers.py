"""
セキュリティヘッダーを付与するミドルウェア。

各ヘッダーの意味:
| ヘッダー                       | 防ぐもの                                                      |
|--------------------------------|---------------------------------------------------------------|
| X-Content-Type-Options: nosniff| ブラウザが Content-Type を推測して JSON を HTML 扱いする事故    |
| X-Frame-Options: DENY          | iframe に埋め込まれてのクリックジャッキング                     |
| Content-Security-Policy        | XSS（読み込めるスクリプト等の出どころを制限）                    |
| Strict-Transport-Security      | HTTPS → HTTP へのダウングレード（本番の HTTPS 時のみ）          |
| Referrer-Policy                | URL に含まれる情報が他サイトへ漏れる                            |
| Permissions-Policy             | カメラ・位置情報などのブラウザ機能の悪用                         |
| Cross-Origin-Opener-Policy     | 別オリジンのウィンドウからの参照（Spectre 系攻撃など）            |
| Cache-Control: no-store        | 個人情報を含む API レスポンスが共有キャッシュに残る              |
"""
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

# API は HTML を返さないので最も厳しい CSP にできる
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
# /docs (Swagger UI) は CDN の JS/CSS を読み込むので少し緩める
DOCS_CSP = (
    "default-src 'self'; "
    "script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "frame-ancestors 'none'"
)
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, hsts: bool) -> None:
        super().__init__(app)
        self.hsts = hsts

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        h = response.headers
        h["X-Content-Type-Options"] = "nosniff"
        h["X-Frame-Options"] = "DENY"
        h["Referrer-Policy"] = "no-referrer"
        h["Permissions-Policy"] = "geolocation=(), camera=(), microphone=(), payment=()"
        h["Cross-Origin-Opener-Policy"] = "same-origin"
        h["Cross-Origin-Resource-Policy"] = "same-site"
        h["Content-Security-Policy"] = DOCS_CSP if request.url.path.startswith(DOCS_PATHS) else API_CSP
        if request.url.path.startswith("/api/"):
            h["Cache-Control"] = "no-store"
        if self.hsts:
            # 一度 HTTPS で受けたら、1 年間は HTTP でアクセスさせない
            h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response
