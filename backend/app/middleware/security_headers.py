"""
セキュリティヘッダー。

| ヘッダー | 防ぐもの |
|---|---|
| X-Content-Type-Options: nosniff | JSON を HTML と誤認させる攻撃 |
| X-Frame-Options / frame-ancestors | クリックジャッキング |
| Content-Security-Policy | XSS（読み込めるリソースの出どころを制限） |
| Strict-Transport-Security | HTTPS → HTTP ダウングレード（本番のみ） |
| Referrer-Policy | URL 内の情報の外部流出 |
| Permissions-Policy | カメラ・位置情報などの悪用 |
| Cross-Origin-Opener/Resource-Policy | 別オリジンからの参照・Spectre 系攻撃 |
| Cache-Control: no-store | 個人情報を含む API レスポンスのキャッシュ |
"""
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
DOCS_CSP = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
            "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; img-src 'self' data: https://fastapi.tiangolo.com; "
            "frame-ancestors 'none'")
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
        if request.url.path.startswith("/api/") and "cache-control" not in h:
            h["Cache-Control"] = "no-store"  # ルーター側で明示した場合（公開商品の ETag 等）はそれを優先
        if self.hsts:
            h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response
