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

from fastapi import Header, HTTPException

SERVICE_TOKEN_HEADER = "X-Service-Token"  # noqa: S105 - a header name, not a secret


async def require_service_token(x_service_token: str | None = Header(default=None)) -> None:
    expected = os.environ.get("INTERNAL_SERVICE_TOKEN", "")
    if not expected or not x_service_token or not hmac.compare_digest(x_service_token, expected):
        raise HTTPException(status_code=401, detail="unauthorized")
