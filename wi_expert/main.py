"""The wi-expert HTTP service (martin-docs plan-expert-server, S02).

Private: no public domain, reached only by wi-web-service (the gate) and
wi-super-root over Railway's private network. GET /health is open; every
other path needs the internal service token (refused if INTERNAL_SERVICE_TOKEN
is unset, except in development), checked for every route in one middleware so
a router added later cannot forget it. Who the user is comes from the gate:
see auth.py.

S02: the skeleton. The expert routers arrive in S03.
"""
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from llm_gateway.api_docs import api_docs_kwargs
from llm_gateway.build_info import build_commit
from llm_gateway.observability import init_error_tracking
from llm_gateway.telemetry import init_telemetry, instrument_app
from wi_common.db.schema_guard import ensure_code_matches_database
from wi_common.db.session import db_manager
from wi_common.security.gate import REQUEST_ID_HEADER
from wi_common.security.service_auth import SERVICE_TOKEN_HEADER, install_http_hardening, service_token_ok
from wi_common.utils.logging import configure_logging

from . import request_id
from .config import get_settings
from .links import router as links_router

configure_logging("wi-expert")
request_id.install_logging_filter()
init_error_tracking("wi-expert")  # Sentry - off until SENTRY_DSN is set
init_telemetry("wi-expert")  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
logger = logging.getLogger("wi_expert")

OPEN_PATHS = frozenset({"/health"})


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await ensure_code_matches_database("wi-expert")
    yield
    await db_manager.close()


app = FastAPI(
    title="Wi Expert",
    description="Everything about experts: onboarding, the twin, chats, Calendar",
    version="0.1.0",
    lifespan=lifespan,
    **api_docs_kwargs(),  # /docs, /redoc, /openapi.json: development only
)


# Registered first, so it runs inside the hardening below: its 401 still
# carries the security headers.
@app.middleware("http")
async def _require_service_token(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    token = request_id.bind(request.headers.get(REQUEST_ID_HEADER))
    try:
        if request.url.path not in OPEN_PATHS and not service_token_ok(request.headers.get(SERVICE_TOKEN_HEADER)):
            logger.warning("request without a valid service token refused", extra={"path": request.url.path})
            return JSONResponse(status_code=401, content={"detail": "unauthorized"})
        return await call_next(request)
    finally:
        request_id.reset(token)


# No browser ever calls this service: no CORS at all, just the headers.
install_http_hardening(app, csp="default-src 'none'; frame-ancestors 'none'")
instrument_app(app)  # request spans, HTTP metrics, X-Request-ID

app.include_router(links_router)


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/health", response_model=None)
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "wi-expert", "commit": build_commit()}


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run("wi_expert.main:app", host=settings.app.host, port=settings.app.port,
                reload=settings.app.env == "development")
