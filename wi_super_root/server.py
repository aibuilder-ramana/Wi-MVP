"""Wi Super Root - the WhatsApp agent endpoint.

The LangGraph agent itself (see docs/agent/LANGGRAPH_AGENT_PLAN.md) -
wi_super_root contains only this agent; the personal-RAG pipeline it
calls into lives in its own top-level package (wi_rag.answer) and is
reached as a tool (see tools/), not as sibling code inside this
package. People recommendations (Circle and Wi Expert) for demo-allowlisted
phones are tacked onto the agent's answer from agent/recommendations/ -
the real agent has no recommend_people tool.

Meta's direct Graph API webhook (whatsapp/webhook.py) is the sole WhatsApp
channel (2026-10, Twilio removed) - this file just hosts the FastAPI app
and mounts it.
"""
import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from llm_gateway.api_docs import api_docs_kwargs
from llm_gateway.build_info import build_commit
from llm_gateway.observability import init_error_tracking
from llm_gateway.pricing import validate as validate_credit_settings
from llm_gateway.telemetry import init_telemetry, instrument_app
from wi_common.db.schema_guard import ensure_code_matches_database
from wi_common.db.session import db_manager
from wi_common.events.log import log_task_exception
from wi_common.security.service_auth import install_http_hardening
from wi_common.utils.logging import configure_logging
from wi_personfinder import ingestion_consumer as personfinder_ingestion_consumer
from wi_rag import ingestion_consumer as rag_ingestion_consumer
from wi_rag import retention as rag_retention
from wi_rag.graph import get_graph_service
from wi_super_root.agent.answers.criticality import canary as criticality_canary
from wi_super_root.agent.answers.criticality import client as criticality_client
from wi_super_root.agent.memory import extraction as memory_extraction
from wi_super_root.agent.memory.chat import retention as retention
from wi_super_root.agent.memory.chat.checkpoints import close_checkpointer, init_checkpointer
from wi_super_root.config import get_settings
from wi_super_root.criticality import local as criticality_local
from wi_super_root.internal_api import router as internal_router
from wi_super_root.whatsapp import recovery as turn_recovery
from wi_super_root.whatsapp.webhook import router as meta_whatsapp_router

configure_logging("wi-super-root")
init_error_tracking("wi-super-root")  # Sentry - off until SENTRY_DSN is set
init_telemetry("wi-super-root")  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
logger = logging.getLogger("wi_super_root")


_GRAPH_RETRY_FIRST_SECONDS = 5
_GRAPH_RETRY_MAX_SECONDS = 300


async def _connect_graph(ready: asyncio.Event, stop: asyncio.Event) -> None:
    """Connects to the knowledge graph (Neo4j), retrying with backoff.

    Neo4j being unreachable must not stop this service starting: WhatsApp
    replies, email, calendar and reminders don't need it. Until it connects,
    only the graph features are unavailable (graph answers fail and say so,
    and the graph-writing consumer waits).
    """
    delay = _GRAPH_RETRY_FIRST_SECONDS
    while not stop.is_set():
        try:
            await get_graph_service().initialize()
        except Exception:
            logger.exception("knowledge graph (Neo4j) unreachable - retrying in %ds; graph features unavailable", delay)
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=delay)
            delay = min(delay * 2, _GRAPH_RETRY_MAX_SECONDS)
            continue
        ready.set()
        logger.info("knowledge graph (Neo4j) connected")
        return


async def _when_graph_ready(
    ready: asyncio.Event, stop: asyncio.Event, run: Callable[[asyncio.Event], Awaitable[None]],
) -> None:
    """Starts `run(stop)` once the graph is connected, or never if stopping first."""
    waiting = asyncio.create_task(ready.wait())
    stopping = asyncio.create_task(stop.wait())
    await asyncio.wait({waiting, stopping}, return_when=asyncio.FIRST_COMPLETED)
    waiting.cancel()
    stopping.cancel()
    if ready.is_set() and not stop.is_set():
        await run(stop)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    validate_credit_settings()
    await ensure_code_matches_database("wi-super-root")
    graph_ready = asyncio.Event()
    stop_graph_connect = asyncio.Event()
    graph_connect_task = asyncio.create_task(_connect_graph(graph_ready, stop_graph_connect))
    graph_connect_task.add_done_callback(log_task_exception("wi_rag_graph_connect"))
    await init_checkpointer()
    # Neither wi_personfinder nor wi_rag has a process of its own - their
    # ingestion consumers piggyback on this already-running service.
    # wi_personfinder's is feature-flagged (off by default); wi_rag's is
    # always on - it is the only thing that writes email into Graphiti,
    # once _connect_graph has the GraphService connected.
    #
    # log_task_exception's done-callback (2026-11-01): without it, an
    # exception raised while one of these tasks runs is completely
    # silent - not even logged - until something later awaits the task
    # (shutdown, below). Confirmed live gap; closed now since these
    # Kafka consumers are the only delivery mechanism for their packages,
    # with no Postgres-polling fallback left once the old design is gone.
    stop_personfinder_consumer = asyncio.Event()
    stop_rag_consumer = asyncio.Event()
    personfinder_consumer_task = asyncio.create_task(
        personfinder_ingestion_consumer.run(stop_personfinder_consumer)
    )
    personfinder_consumer_task.add_done_callback(log_task_exception("wi_personfinder_ingestion_consumer"))
    # Writes into the graph, so it starts only once the graph is connected
    # (otherwise every event would fail and be dead-lettered). The retention
    # sweep below starts at once: it already retries each interval, so it
    # purges as soon as Neo4j answers.
    rag_consumer_task = asyncio.create_task(
        _when_graph_ready(graph_ready, stop_rag_consumer, rag_ingestion_consumer.run)
    )
    rag_consumer_task.add_done_callback(log_task_exception("wi_rag_ingestion_consumer"))
    rag_retention_task = asyncio.create_task(rag_retention.run(stop_rag_consumer))
    rag_retention_task.add_done_callback(log_task_exception("wi_rag_retention"))
    # Chats older than AGENT_CHAT_RETENTION_DAYS become a summary (retention.py).
    chat_retention_task = asyncio.create_task(retention.run(stop_rag_consumer))
    chat_retention_task.add_done_callback(log_task_exception("wi_agent_chat_retention"))
    # Saves what is worth keeping from the user's own messages once a chat goes quiet (extraction.py).
    memory_extraction_task = asyncio.create_task(memory_extraction.run(stop_rag_consumer))
    memory_extraction_task.add_done_callback(log_task_exception("wi_agent_memory_extraction"))
    # A bad criticality bundle or Jev URL fails startup here, as it did the old service.
    if criticality_local.configured():
        criticality_local.engine()
    # Checks the criticality path with a made-up question; returns at
    # once when CRITICALITY_URL is unset.
    canary_task = asyncio.create_task(criticality_canary.run(stop_rag_consumer))
    canary_task.add_done_callback(log_task_exception("wi_agent_criticality_canary"))
    # Answers (or apologises for) messages a restart cut off (whatsapp/recovery.py).
    recovery_task = asyncio.create_task(turn_recovery.run(stop_rag_consumer))
    recovery_task.add_done_callback(log_task_exception("wi_agent_turn_recovery"))
    yield
    stop_personfinder_consumer.set()
    stop_rag_consumer.set()
    await personfinder_consumer_task
    await rag_consumer_task
    await rag_retention_task
    await chat_retention_task
    await memory_extraction_task
    await canary_task
    await recovery_task
    await criticality_client.aclose()
    stop_graph_connect.set()
    await graph_connect_task
    await close_checkpointer()
    try:
        await get_graph_service().close()
    except Exception:
        logger.warning("closing the graph connection failed", exc_info=True)
    await db_manager.close()


app = FastAPI(
    title="Wi Super Root",
    description="The LangGraph WhatsApp agent",
    version="0.2.0",
    lifespan=lifespan,
    **api_docs_kwargs(),  # /docs, /redoc, /openapi.json: development only
)

# Public only for the Meta webhook (signature-checked); everything under
# /internal needs the service token. No browser calls this: no CORS.
install_http_hardening(app, csp="default-src 'none'; frame-ancestors 'none'")
instrument_app(app)  # request spans, HTTP metrics, X-Request-ID

app.include_router(meta_whatsapp_router)
app.include_router(internal_router)


@app.get("/health", response_model=None)
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "wi-super-root", "commit": build_commit()}


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "wi_super_root.server:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
