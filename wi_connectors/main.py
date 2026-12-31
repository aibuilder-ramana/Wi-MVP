"""wi_connectors - every data source Wi connects to, publishing to Kafka.

    core/          shared by every source: the sync (sync.py), one item at a
                   time (ingest.py), Postgres (persistence.py) and Kafka
                   (kafka.py) - see README.md for the flow
    wi_google/     Gmail via Pub/Sub push, Calendar via its own webhook
                   (see its __init__ for both flows)
    wi_linkedin/   LinkedIn profile lookup (called in-process by
                   wi_web_service and wi_super_root today)

Nothing here touches Graphiti or RAG - wi_consumers (wi_rag, wi_nudges,
wi_personfinder) read the ingestion-events topic and do their own thing.

In addition to periodic Google watch recovery, this process runs the outbox relay (Postgres
IngestionEvent rows -> ingestion-events topic) and wi_google's Gmail and
Calendar push consumers. Schema changes are Alembic's job (migrations/), run as a deploy
step - never created on boot.
"""
import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from llm_gateway.api_docs import api_docs_kwargs
from llm_gateway.observability import init_error_tracking
from llm_gateway.pricing import validate as validate_credit_settings
from llm_gateway.telemetry import init_telemetry, instrument_app
from wi_common.db.schema_guard import ensure_code_matches_database
from wi_common.db.session import db_manager
from wi_common.security.service_auth import install_http_hardening
from wi_common.utils.logging import configure_logging
from wi_connectors.api import router as core_router
from wi_connectors.config import get_settings
from wi_connectors.core.kafka import log_task_exception, run_outbox_relay
from wi_connectors.wi_google import calendar_push_consumer, recovery
from wi_connectors.wi_google import push_consumer as gmail_push_consumer
from wi_connectors.wi_google.api import router as google_router

configure_logging("wi-connectors")
init_error_tracking("wi-ingestion")  # Sentry - off until SENTRY_DSN is set
init_telemetry("wi-ingestion")  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
logger = logging.getLogger("wi_connectors")

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    validate_credit_settings()
    await ensure_code_matches_database("wi-ingestion")
    # Each task gets log_task_exception's done-callback so a crash is logged
    # immediately instead of silently swallowed until shutdown.
    stop = asyncio.Event()
    tasks = {
        "wi_google_watch_recovery": asyncio.create_task(recovery.run(stop)),
        "wi_connectors_outbox_relay": asyncio.create_task(run_outbox_relay(stop=stop)),
        "wi_connectors_gmail_push_consumer": asyncio.create_task(gmail_push_consumer.run(stop=stop)),
        "wi_connectors_calendar_push_consumer": asyncio.create_task(calendar_push_consumer.run(stop=stop)),
    }
    for name, task in tasks.items():
        task.add_done_callback(log_task_exception(name))
    yield
    stop.set()
    for task in tasks.values():
        await task
    await db_manager.close()


app = FastAPI(
    title="wi-connectors",
    description="Every data source Wi connects to, publishing to Kafka",
    version="0.1.0",
    lifespan=lifespan,
    **api_docs_kwargs(),  # /docs, /redoc, /openapi.json: development only
)

# No browser ever calls this service: no CORS at all, just the headers.
install_http_hardening(app, csp="default-src 'none'; frame-ancestors 'none'")
instrument_app(app)  # request spans, HTTP metrics, X-Request-ID

app.include_router(core_router)
app.include_router(google_router)


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "wi_connectors.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
