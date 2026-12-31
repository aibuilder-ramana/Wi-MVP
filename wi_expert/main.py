"""The wi-expert HTTP service (martin-docs plan-expert-server, S02).

Private: no public domain, reached only by wi-web-service (the gate) and
wi-super-root over Railway's private network. GET /health is open; every
other path needs the internal service token (refused if INTERNAL_SERVICE_TOKEN
is unset, except in development), checked for every route in one middleware so
a router added later cannot forget it. Who the user is comes from the gate:
see auth.py.

The four expert packages (expert_onboarding, twin_training, expert_chats,
expert_calendar) moved here from wi_web_service in S03, with the same paths,
and S04 deleted the old copy there. The gate (wi_web_service/experts/gate/)
forwards every expert route here.
"""
import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from llm_gateway.api_docs import api_docs_kwargs
from llm_gateway.build_info import build_commit
from llm_gateway.observability import init_error_tracking
from llm_gateway.pricing import validate as validate_credit_settings
from llm_gateway.telemetry import init_telemetry, instrument_app
from wi_common.config import get_settings as get_data_access_settings
from wi_common.credits import CreditError
from wi_common.db.schema_guard import ensure_code_matches_database
from wi_common.db.session import db_manager
from wi_common.security.gate import REQUEST_ID_HEADER
from wi_common.security.service_auth import SERVICE_TOKEN_HEADER, install_http_hardening, service_token_ok
from wi_common.utils.logging import configure_logging

from . import request_id
from .config import get_settings
from .expert_calendar import alerts as calendar_alerts
from .expert_calendar import jobs as booking_jobs
from .expert_calendar.google_routes import router as expert_calendar_google_router
from .expert_calendar.router import router as expert_calendar_router
from .expert_calendar.setup import router as expert_availability_router
from .expert_chats.booking import router as expert_booking_router
from .expert_chats.directory import router as expert_directory_router
from .expert_chats.internal import router as expert_chats_internal_router
from .expert_chats.public_profile import router as expert_public_router
from .expert_chats.router import router as expert_chats_router
from .expert_chats.suggest import router as expert_suggest_router
from .expert_onboarding.google import callback_router as expert_google_callback_router
from .expert_onboarding.google import router as expert_google_router
from .expert_onboarding.internal import router as expert_onboarding_internal_router
from .expert_onboarding.router import router as expert_onboarding_router
from .expert_onboarding.signin import router as expert_onboarding_signin_router
from .expert_onboarding.v3 import router as expert_onboarding_v3_router
from .expert_onboarding.verify import router as expert_onboarding_verify_router
from .links import router as links_router
from .summary import router as summary_router
from .twin_training.router import router as expert_twin_training_router

configure_logging("wi-expert")
request_id.install_logging_filter()
init_error_tracking("wi-expert")  # Sentry - off until SENTRY_DSN is set
init_telemetry("wi-expert")  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
logger = logging.getLogger("wi_expert")
get_settings()  # validated now: outside development the service does not start without EXPERT_SIGNING_KEY
# or with an empty EXPERT_LLM_MODEL. Which model the expert features use, once, in the logs:
_llm = get_data_access_settings().llm
logger.info("expert model", extra={
    "provider": _llm.provider,
    "model": get_settings().app.expert_llm_model if _llm.provider == "openai" else _llm.model,
    "fallback_to_main_model": _llm.provider != "openai",
})

OPEN_PATHS = frozenset({"/health"})


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    validate_credit_settings()
    await ensure_code_matches_database("wi-expert")
    app_settings = get_settings().app
    loops = []
    if app_settings.expert_calendar_enabled:
        loops.append(asyncio.create_task(booking_jobs.run_loop()))
    if (app_settings.expert_calendar_enabled and app_settings.expert_google_calendar_enabled
            and app_settings.expert_availability_v2):
        loops.append(asyncio.create_task(calendar_alerts.run_loop()))
    yield
    for loop in loops:
        loop.cancel()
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

# The same routers, in the same order, as wi_web_service/main.py had them before S04.
app.include_router(expert_onboarding_router)
app.include_router(expert_twin_training_router)
app.include_router(expert_onboarding_verify_router)
app.include_router(expert_onboarding_v3_router)
app.include_router(expert_onboarding_signin_router)
app.include_router(expert_onboarding_internal_router)
app.include_router(expert_chats_internal_router)
app.include_router(links_router)  # POST /internal/expert-chats/links/resolve: the gate's /c/{token}
app.include_router(summary_router)  # GET /internal/experts/summary: the web's /api/me
app.include_router(expert_chats_router)
app.include_router(expert_calendar_router)
app.include_router(expert_availability_router)
app.include_router(calendar_alerts.router)
app.include_router(expert_suggest_router)  # /internal/experts/suggest(ions): the web chat's expert card
app.include_router(expert_booking_router)  # POST /api/experts/{id}/book: the booking sheet on Wi's card
app.include_router(expert_directory_router)  # /api/experts: the user app's experts, then the real chats
app.include_router(expert_public_router)  # /api/public/experts/{id}: the expert's public page, no sign-in
app.include_router(expert_calendar_google_router)
app.include_router(expert_google_router)
app.include_router(expert_google_callback_router)


@app.exception_handler(CreditError)
async def credit_error(request: Request, exc: CreditError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"detail": exc.detail})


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
