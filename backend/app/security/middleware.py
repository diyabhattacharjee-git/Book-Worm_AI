"""CSRF protection and security headers.

Auth uses a SameSite=Lax HttpOnly cookie. As a second layer, every state-changing
API request must carry the custom header `X-Requested-With`. Browsers cannot send
custom headers cross-origin without a CORS preflight, which our CORS policy only
allows for FRONTEND_ORIGIN, so forged form posts from other sites are rejected.

Both are plain ASGI middleware (not BaseHTTPMiddleware), so streamed responses such
as the assistant's Server-Sent Events pass straight through without being buffered,
and a client disconnect reaches the endpoint directly."""

from __future__ import annotations

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Server-to-server webhooks (no browser, no cookies, so no CSRF risk). None at the moment.
CSRF_EXEMPT_PATHS: set[str] = set()


class CSRFHeaderMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path", "")
            has_header = any(k == b"x-requested-with" and v for k, v in scope.get("headers", []))
            if (scope.get("method") not in SAFE_METHODS and path.startswith("/api/")
                    and path not in CSRF_EXEMPT_PATHS and not has_header):
                response = JSONResponse(status_code=403, content={"detail": "Missing X-Requested-With header"})
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        immutable_media = scope.get("path", "").startswith(("/uploads/", "/api/media/"))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                if immutable_media:
                    headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; sandbox"
                    headers["Cache-Control"] = "public, max-age=31536000, immutable"  # names are random and never reused
            await send(message)

        await self.app(scope, receive, send_with_headers)
