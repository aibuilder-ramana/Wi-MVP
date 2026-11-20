"""Authentication for everything that is not a user's browser session.

- Internal/admin routes (service to service, ops tooling): the shared
  INTERNAL_SERVICE_TOKEN in the X-Service-Token header. Callers attach it
  with service_headers(). Missing token config refuses every call outside
  APP_ENV=development - fail closed, never silently open.
- Gmail Pub/Sub push: Google's signed OIDC token (verify_pubsub_push).

Also the browser-facing hardening every public app installs:
install_http_hardening(app) adds the CORS allowlist and security headers.
"""
import hmac
import logging
from collections.abc import Awaitable, Callable
from typing import Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Request, Response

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


def verify_google_oidc(authorization: str | None, *, audience: str, service_account: str, purpose: str) -> bool:
    """True if `authorization` is "Bearer <token>" for a valid Google-signed
    OIDC token: signature, expiry, audience and the signing service account
    (verified email) are all checked. Used for every call Google makes to us
    (Gmail Pub/Sub push, Cloud Tasks). `purpose` names the caller in logs."""
    if not authorization or not authorization.startswith("Bearer "):
        return False
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    try:
        claims = id_token.verify_oauth2_token(
            authorization.removeprefix("Bearer ").strip(), google_requests.Request(), audience=audience,
        )
    except (ValueError, GoogleAuthError):     # bad, expired or wrong-audience token; certs unreachable
        logger.warning("%s refused: invalid OIDC token", purpose)
        return False
    return claims.get("email") == service_account and bool(claims.get("email_verified"))


def verify_pubsub_push(authorization: str | None) -> bool:
    """True if the push carries a valid Google-signed OIDC token for our
    subscription. Unconfigured means refused, except in development."""
    security = get_settings().security
    if not security.gmail_pubsub_audience or not security.gmail_pubsub_service_account:
        if _is_development():
            return True
        logger.error("gmail pubsub push refused: GMAIL_PUBSUB_AUDIENCE / GMAIL_PUBSUB_SERVICE_ACCOUNT not set")
        return False
    return verify_google_oidc(
        authorization, audience=security.gmail_pubsub_audience,
        service_account=security.gmail_pubsub_service_account, purpose="gmail pubsub push",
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

    @app.middleware("http")
    async def _security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        for name, value in headers.items():
            response.headers.setdefault(name, value)
        # Pages and API answers can carry personal data: never cache them.
        # Static assets (fonts, images, css) keep the server's caching.
        if not request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    if browser_facing:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=get_settings().security.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Content-Type", "Authorization"],
        )
