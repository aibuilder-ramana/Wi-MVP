"""Error tracking (Sentry), off until SENTRY_DSN is set. Lives here, in the
lowest-level package, so every service (llm-gateway included) shares one
implementation; wi_common.observability re-exports it.

Every service calls init_error_tracking("<service name>") once at startup.
With no SENTRY_DSN it does nothing, so this ships safely before a Sentry
project exists. With one, unhandled exceptions and logger.error /
logger.exception records are reported, tagged with the service name.

Privacy: Wi handles email and WhatsApp text, which must never leave in an
error report. send_default_pii is off (no IPs, cookies or user details),
request bodies are never attached, and before_send drops request data and
local variables from every event as a second safeguard.
"""
import logging
import os
from typing import Any

from llm_gateway.pii import mask_text

logger = logging.getLogger("llm_gateway.observability")

_initialised = False


def _scrub(event: Any, _hint: Any) -> Any:  # sentry_sdk.types.Event is a TypedDict
    """Removes anything that could carry message or email content."""
    request = event.get("request")
    if isinstance(request, dict):
        for key in ("data", "cookies", "headers", "query_string"):
            request.pop(key, None)
        # Link tokens in the path (/c/<token>, /expert/<token>) and any query.
        if isinstance(request.get("url"), str):
            request["url"] = mask_text(request["url"])
    for exception in (event.get("exception") or {}).get("values") or []:
        for frame in (exception.get("stacktrace") or {}).get("frames") or []:
            frame.pop("vars", None)
    event.pop("extra", None)
    return event


def init_error_tracking(service: str) -> bool:
    """Starts Sentry for this process if SENTRY_DSN is set. True if started."""
    global _initialised
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn or _initialised:
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.logging import LoggingIntegration
    except ImportError:
        logger.warning("SENTRY_DSN is set but sentry-sdk is not installed; error tracking is off")
        return False
    sentry_sdk.init(
        dsn=dsn,
        environment=os.environ.get("APP_ENV", "development"),
        release=os.environ.get("RAILWAY_GIT_COMMIT_SHA") or None,
        server_name=service,
        send_default_pii=False,
        max_request_body_size="never",
        include_local_variables=False,
        traces_sample_rate=0.0,
        integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
        before_send=_scrub,
    )
    sentry_sdk.set_tag("service", service)
    _initialised = True
    logger.info("error tracking on", extra={"service": service})
    return True
