"""The wi-criticality HTTP service: GET /health (liveness), GET /ready (set up
and able to classify, see readiness.py) and POST /v1/classify.

Private: no public domain, and /v1/* needs the internal service token
(refused if INTERNAL_SERVICE_TOKEN is unset, in every environment). No
database, no Kafka, no user identifiers.
"""
import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from llm_gateway.api_docs import api_docs_kwargs
from llm_gateway.build_info import build_commit
from llm_gateway.logging_config import configure_logging
from llm_gateway.observability import init_error_tracking
from llm_gateway.security import install_security_headers, require_service_token
from llm_gateway.telemetry import init_telemetry, instrument_app

from .breaker import CircuitBreaker
from .bundle import load_bundle
from .config import Settings, get_settings
from .contract import ClassifyRequest, ClassifyResponse
from .engine import Engine
from .providers import JevProvider, Provider
from .readiness import SelfCheck

SERVICE = "wi-criticality"
logger = logging.getLogger("wi_criticality")


async def _invalid_request(request: Request, exc: Exception) -> JSONResponse:
    """422 naming the bad fields only - FastAPI's default repeats the values,
    which here are the user's words."""
    errors = exc.errors() if isinstance(exc, RequestValidationError) else []
    return JSONResponse(status_code=422, content={"detail": [{"loc": e["loc"], "type": e["type"]} for e in errors]})


def create_app(
    settings: Settings | None = None, provider: Provider | None = None, *, self_check: bool = True,
) -> FastAPI:
    """Builds the app. An invalid bundle or JEV_BASE_URL fails startup, so a
    bad release never replaces the running one. A missing API key does not:
    the process runs, answers "provider_error" and is never ready.
    self_check=False (tests) skips the startup classification."""
    settings = settings or get_settings()
    bundle = load_bundle(settings.bundle)
    timeout = settings.jev_timeout_ms / 1000
    chosen = provider or JevProvider(settings.jev_api_key, settings.jev_base_url, timeout)
    if provider is None and not settings.jev_api_key:
        logger.warning("JEV_API_KEY is not set; every classification will be unknown")
    engine = Engine(
        bundle, chosen, CircuitBreaker(settings.breaker_failures, settings.breaker_cooldown_seconds), timeout,
        settings.log_hmac_key,
    )

    check = SelfCheck(engine, api_key_set=bool(settings.jev_api_key))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info("started", extra={"config_version": bundle.version, "model": bundle.model})
        running = asyncio.create_task(check.run()) if self_check else None
        yield
        if running is not None:
            running.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await running
        await chosen.aclose()

    app = FastAPI(
        title="Wi Criticality", description="How personally critical is a request?", version="0.1.0",
        lifespan=lifespan, **api_docs_kwargs(),
    )
    install_security_headers(app)
    instrument_app(app)
    app.add_exception_handler(RequestValidationError, _invalid_request)

    @app.get("/health", response_model=None)
    async def health() -> dict[str, str]:
        return {"status": "healthy", "service": SERVICE, "commit": build_commit(), "config_version": bundle.version}

    @app.get("/ready", response_model=None)
    async def ready() -> JSONResponse:
        passed, body = check.report()
        return JSONResponse(status_code=200 if passed else 503, content=body)

    @app.post("/v1/classify", dependencies=[Depends(require_service_token)])
    async def classify(request: ClassifyRequest) -> ClassifyResponse:
        return await engine.classify(request)

    return app


configure_logging(SERVICE)
init_error_tracking(SERVICE)  # Sentry - off until SENTRY_DSN is set
init_telemetry(SERVICE)  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
app = create_app()
