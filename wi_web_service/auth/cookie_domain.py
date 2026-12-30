"""The Domain= for Wi's sign-in cookies, per request.

SESSION__COOKIE_DOMAIN (getwi.app) lets one sign-in cover every getwi.app host. But the
same app also answers on other names (askwi.ai, the railway.app address), and a browser
throws away a cookie whose Domain doesn't match the page's host. So on askwi.ai the
WhatsApp code was accepted, the page reloaded, and the person was still signed out -
eight tries in a row on 2026-12-30 (W-163).

Rule: use the configured domain when the request's host is that domain or under it;
on any other host, no Domain= (the cookie belongs to that host alone). With no request
host known (scripts, tests that build a response by hand), the configured domain as before.
"""
from contextvars import ContextVar

from starlette.types import ASGIApp, Receive, Scope, Send

from wi_common.security.public_hosts import on_host
from wi_web_service.config import get_settings

_request_host: ContextVar[str] = ContextVar("wi_request_host", default="")


class RequestHostMiddleware:
    """Remembers the request's Host for cookie_domain(). Plain ASGI, so the value is
    visible inside the route (BaseHTTPMiddleware runs the route in another task)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        host = ""
        for name, value in scope.get("headers", []):
            if name == b"host":
                host = value.decode("latin-1")
                break
        token = _request_host.set(host.rsplit(":", 1)[0].strip().lower())
        try:
            await self.app(scope, receive, send)
        finally:
            _request_host.reset(token)


def cookie_domain() -> str | None:
    """Domain= for a sign-in cookie set (or cleared) in this request."""
    configured = get_settings().session.cookie_domain.strip()
    if not configured:
        return None
    host = _request_host.get()
    base = configured.lstrip(".").lower()
    if host and host != base and not host.endswith("." + base):
        return None
    return configured


def on_this_host(url: str) -> str:
    """A Google return address on the domain this request came in on (askwi.ai or
    beta.getwi.app), so the person comes back where they started (public_hosts.py)."""
    return on_host(url, _request_host.get())
