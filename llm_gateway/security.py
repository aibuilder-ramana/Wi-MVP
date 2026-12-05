"""Auth for the gateway's HTTP API.

Every /v1/* route needs the internal service token (same header and secret as
wi_common.security.service_auth; this package sits below wi_common, so it
can't import it). Fails closed: with INTERNAL_SERVICE_TOKEN unset, every
/v1/* request is refused - each call spends our provider credit.

No Wi service calls these routes today (they use llm_gateway in-process), so
refusing them breaks nothing. /health stays open for Railway.
"""
import hmac
import logging
import os
from collections.abc import Awaitable, Callable
from urllib.parse import parse_qsl

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse

logger = logging.getLogger("llm_gateway.security")

SERVICE_TOKEN_HEADER = "X-Service-Token"  # noqa: S105 - a header name, not a secret


async def require_service_token(x_service_token: str | None = Header(default=None)) -> None:
    expected = os.environ.get("INTERNAL_SERVICE_TOKEN", "")
    if not expected or not x_service_token or not hmac.compare_digest(x_service_token, expected):
        raise HTTPException(status_code=401, detail="unauthorized")


# The same response headers wi_common.security.service_auth sets on the other
# services (this package sits below wi_common and can't import it). The
# gateway never serves a browser, so these are defence in depth.
SECURITY_HEADERS = {
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-store",
}


def duplicate_query_keys(query_string: str) -> list[str]:
    """Names that appear more than once in a query string, after percent-
    decoding (so ?a=1&%61=2 counts as a repeat), in first-seen order. The
    split is the one Starlette itself uses (parse_qsl, "&" only)."""
    seen: set[str] = set()
    repeated: list[str] = []
    for key, _ in parse_qsl(query_string, keep_blank_values=True):
        if key in seen and key not in repeated:
            repeated.append(key)
        seen.add(key)
    return repeated


DUPLICATE_QUERY_DETAIL = "Each query parameter may appear only once"

# Names under which a credential could be passed in a URL. No Wi route takes
# any of them; a request that tries is refused, so a client can't get into
# the habit and put a secret in logs, history or a Referer (CASA 2.1.1).
# OAuth callbacks' code/state and Meta's own webhook handshake
# (hub.verify_token, Meta's protocol) are not on the list.
CREDENTIAL_QUERY_NAMES = frozenset({
    "access_token", "refresh_token", "id_token", "token", "auth_token", "service_token", "x-service-token",
    "api_key", "apikey", "key", "secret", "client_secret", "password", "passwd", "pwd",
    "session", "sessionid", "session_id", "jwt", "authorization", "otp",
})
CREDENTIAL_QUERY_DETAIL = "Credentials are not accepted in the URL; send them in a header, cookie or request body"


def credential_query_keys(query_string: str) -> list[str]:
    """Names in the query string that look like a credential (case-insensitive)."""
    return sorted({key for key, _ in parse_qsl(query_string, keep_blank_values=True)
                   if key.strip().lower() in CREDENTIAL_QUERY_NAMES})


def install_query_guard(app: FastAPI) -> None:
    """Every Wi service installs this; both checks run before any route.
    - HTTP parameter pollution (CASA 5.1.1): a request that repeats a query
      parameter (?user=a&user=b) is refused with 400, so no code ever has to
      choose between conflicting values and no two layers (proxy,
      framework, handler) can disagree about which one won.
    - Credentials in the URL (CASA 2.1.1): ?token=, ?api_key=, ?password=
      and the like are refused with 400.
    Only parameter names are logged, never values."""
    @app.middleware("http")
    async def _refuse_duplicate_query_params(
        request: Request, call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        repeated = duplicate_query_keys(request.url.query)
        if repeated:
            logger.warning("repeated query parameter refused", extra={"path": request.url.path, "params": repeated[:5]})
            return JSONResponse(status_code=400, content={"detail": DUPLICATE_QUERY_DETAIL})
        credentials = credential_query_keys(request.url.query)
        if credentials:
            logger.warning("credential in query string refused", extra={"path": request.url.path, "params": credentials[:5]})
            return JSONResponse(status_code=400, content={"detail": CREDENTIAL_QUERY_DETAIL})
        return await call_next(request)


def install_security_headers(app: FastAPI) -> None:
    install_query_guard(app)   # inside the headers middleware, so its 400 carries them too

    @app.middleware("http")
    async def _security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response
