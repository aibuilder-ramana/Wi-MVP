"""Authentication for everything that is not a user's browser session.

- Internal/admin routes (service to service, ops tooling): the shared
  INTERNAL_SERVICE_TOKEN in the X-Service-Token header. Callers attach it
  with service_headers(). Missing token config refuses every call outside
  APP_ENV=development - fail closed, never silently open.
- Gmail Pub/Sub push: Google's signed OIDC token (verify_pubsub_push).

Also the browser-facing hardening every public app installs:
install_http_hardening(app) adds the CORS allowlist, security headers and the
repeated-query-parameter guard (llm_gateway.security.install_query_guard).
"""
import hmac
import logging
from collections.abc import Awaitable, Callable
from typing import Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from llm_gateway.security import install_query_guard
from wi_common.config import get_settings

logger = logging.getLogger("wi_common.security.service_auth")

SERVICE_TOKEN_HEADER = "X-Service-Token"  # noqa: S105 - a header name, not a secret


def _is_development() -> bool:
    return get_settings().app.env == "development"


def service_token_ok(presented: str | None) -> bool:
    expected = get_settings().security.internal_service_token
    if not expected:
        return _is_development()
    if not presented:
        return False
    return hmac.compare_digest(presented.encode(), expected.encode())


async def require_service_token(x_service_token: str | None = Header(default=None)) -> None:
    """FastAPI dependency for internal/admin routes."""
    if not service_token_ok(x_service_token):
        raise HTTPException(status_code=401, detail="unauthorized")


def service_headers() -> dict[str, str]:
    token = get_settings().security.internal_service_token
    return {SERVICE_TOKEN_HEADER: token} if token else {}


def verify_pubsub_push(authorization: str | None) -> bool:
    """True if the push carries a valid Google-signed OIDC token for our
    subscription: signature, expiry, audience and the signing service
    account are all checked. Unconfigured means refused, except in
    development."""
    security = get_settings().security
    if not security.gmail_pubsub_audience or not security.gmail_pubsub_service_account:
        if _is_development():
            return True
        logger.error("gmail pubsub push refused: GMAIL_PUBSUB_AUDIENCE / GMAIL_PUBSUB_SERVICE_ACCOUNT not set")
        return False
    if not authorization or not authorization.startswith("Bearer "):
        return False
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    try:
        claims = id_token.verify_oauth2_token(
            authorization.removeprefix("Bearer ").strip(), google_requests.Request(),
            audience=security.gmail_pubsub_audience,
        )
    except (ValueError, GoogleAuthError):     # bad, expired or wrong-audience token; certs unreachable
        logger.warning("gmail pubsub push refused: invalid OIDC token")
        return False
    return (
        claims.get("email") == security.gmail_pubsub_service_account
        and bool(claims.get("email_verified"))
    )


SECURITY_HEADERS = {
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    # Our responses are only ever loaded by our own pages.
    "Cross-Origin-Resource-Policy": "same-origin",
}


# Public images other sites may show: the Wi logo and the expert pictures
# (illustrations, no personal data), which the ChatGPT/Claude connector's
# cards load from inside those apps. Everything else stays same-origin.
EMBEDDABLE_PREFIXES = ("/static/experts/",)
EMBEDDABLE_FILES = frozenset({"/static/wi-logo.png"})

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def cross_site_refused(request: Request) -> bool:
    """Anti-CSRF on top of the SameSite=Lax session cookie (CASA 3.1.5): a
    state-changing request (POST, PATCH, DELETE, ...) a browser sends from
    another site is refused. Browsers say where a request came from in
    Sec-Fetch-Site (and Origin); allowed are our own origin, a direct
    navigation ("none") and the CORS allowlist. Server-to-server callers
    (webhooks, our own services) send neither header and are unaffected;
    they have their own authentication. This decides nothing about who
    the caller is (CASA 6.3.1) - it only refuses a forged browser request."""
    if request.method in _SAFE_METHODS:
        return False
    fetch_site = request.headers.get("sec-fetch-site")
    origin = request.headers.get("origin")
    if fetch_site in ("same-origin", "none"):
        return False
    if origin:
        if origin in get_settings().security.cors_origins:
            return False
        own_host = request.headers.get("host", "")
        return origin.split("://", 1)[-1] != own_host
    # No Origin: only a cross-site browser request says so, via Sec-Fetch-Site.
    return fetch_site in ("cross-site", "same-site")


def install_http_hardening(app: FastAPI, *, csp: str | None = None, browser_facing: bool = False) -> None:
    """Security headers on every response; for a browser-facing app also
    a CORS allowlist (CORS_ALLOWED_ORIGINS) - never "*" with credentials."""
    headers = dict(SECURITY_HEADERS)
    if csp:
        headers["Content-Security-Policy"] = csp
    if browser_facing:
        # Cross-origin isolation without breaking the few cross-origin images
        # we show (Google profile pictures): they load, just without cookies.
        headers["Cross-Origin-Embedder-Policy"] = "credentialless"

    # Registered first, so it runs inside the headers middleware below and
    # its 400 still carries the security headers.
    install_query_guard(app)

    @app.middleware("http")
    async def _security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        path = request.url.path
        if path in EMBEDDABLE_FILES or (path.startswith(EMBEDDABLE_PREFIXES) and ".." not in path):
            response.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
        for name, value in headers.items():
            response.headers.setdefault(name, value)
        # Pages and API answers can carry personal data: never cache them.
        # Static assets (fonts, images, css) keep the server's caching.
        if not request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    if browser_facing:
        @app.middleware("http")
        async def _refuse_cross_site(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
            if cross_site_refused(request):
                logger.warning("cross-site request refused", extra={"path": request.url.path, "method": request.method})
                return JSONResponse(status_code=403, content={"detail": "Cross-site request refused"})
            return await call_next(request)

        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=get_settings().security.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Content-Type", "Authorization"],
        )
