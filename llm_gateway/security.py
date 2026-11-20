"""Auth for the gateway's HTTP API.

Every /v1/* route needs the internal service token (same header and secret as
wi_common.security.service_auth; this package sits below wi_common, so it
can't import it). Fails closed: with INTERNAL_SERVICE_TOKEN unset, every
/v1/* request is refused - each call spends our provider credit.

No Wi service calls these routes today (they use llm_gateway in-process), so
refusing them breaks nothing. /health stays open for Railway.
"""
import hmac
import os
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Header, HTTPException, Request, Response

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


def install_security_headers(app: FastAPI) -> None:
    @app.middleware("http")
    async def _security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response
