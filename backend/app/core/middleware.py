"""ASGI-Middleware: CSRF-Schutz, Sicherheits-Header, Begrenzung der Request-Größe."""
from __future__ import annotations

import hmac
import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
CSRF_EXEMPT = {"/api/health"}


def _cookies(scope: Scope) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in scope.get("headers", []):
        if k == b"cookie":
            for part in v.decode("latin-1").split(";"):
                if "=" in part:
                    name, _, val = part.strip().partition("=")
                    out[name] = val
    return out


def _header(scope: Scope, name: bytes) -> str | None:
    for k, v in scope.get("headers", []):
        if k == name:
            return v.decode("latin-1")
    return None


async def _json_error(send: Send, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
    await send({"type": "http.response.body", "body": body})


class CSRFMiddleware:
    """Double-Submit-Cookie: Bei schreibenden API-Requests muss der Header X-CSRF-Token
    dem Cookie lh_csrf entsprechen. Zusammen mit SameSite=Lax schützt das gegen CSRF."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            path = scope.get("path", "")
            if path.startswith("/api/") and path not in CSRF_EXEMPT:
                cookie = _cookies(scope).get("lh_csrf")
                header = _header(scope, b"x-csrf-token")
                if not cookie or not header or not hmac.compare_digest(cookie, header):
                    await _json_error(send, 403, "CSRF-Prüfung fehlgeschlagen. Bitte Seite neu laden.")
                    return
        await self.app(scope, receive, send)


class BodySizeLimitMiddleware:
    """Lehnt zu große Requests ab (Content-Length und gestreamte Bodies)."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        cl = _header(scope, b"content-length")
        if cl and cl.isdigit() and int(cl) > self.max_bytes:
            await _json_error(send, 413, f"Datei zu groß (max. {self.max_bytes // (1024 * 1024)} MB).")
            return
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            msg = await receive()
            if msg["type"] == "http.request":
                received += len(msg.get("body", b""))
                if received > self.max_bytes:
                    raise _TooLarge()
            return msg

        try:
            await self.app(scope, limited_receive, send)
        except _TooLarge:
            await _json_error(send, 413, f"Datei zu groß (max. {self.max_bytes // (1024 * 1024)} MB).")


class _TooLarge(Exception):
    pass


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                existing = {k.lower() for k, _ in headers}
                extra = {
                    b"x-content-type-options": b"nosniff",
                    b"x-frame-options": b"DENY",
                    b"referrer-policy": b"same-origin",
                    b"permissions-policy": b"camera=(self), geolocation=(), microphone=()",
                    b"content-security-policy": (
                        b"default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                        b"script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
                        b"form-action 'self'"
                    ),
                }
                for k, v in extra.items():
                    if k not in existing:
                        headers.append((k, v))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)
