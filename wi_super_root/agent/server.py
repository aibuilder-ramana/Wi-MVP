"""Wi Super Root - the WhatsApp agent endpoint.

The LangGraph agent itself (see docs/LANGGRAPH_AGENT_PLAN.md) -
wi_super_root contains only this agent; the personal-RAG pipeline it
calls into lives in its own top-level package (wi_answer_query) and is
reached as a tool (see tools/), not as sibling code inside this
package. Demo accounts bypass the agent entirely (see agent/pipeline.py)
straight to wi_demo, which also owns people-recommendation now - the
real agent has no recommend_people tool.

Meta's direct Graph API webhook (meta_webhook.py) is the sole WhatsApp
channel (2026-10, Twilio removed) - this file just hosts the FastAPI app
and mounts it.
"""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from wi_personfinder import ingestion_consumer as personfinder_ingestion_consumer
from wi_rag import ingestion_consumer as rag_ingestion_consumer

from wi_data_access.event_log import log_task_exception
from wi_data_access.graphiti import get_graph_service
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.logging import configure_logging

from .channel.internal_api import router as internal_router
from .channel.meta_webhook import router as meta_whatsapp_router
from .checkpointer import close_checkpointer, init_checkpointer
from .config import get_settings

configure_logging("wi-super-root")
logger = logging.getLogger("wi_super_root")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await get_graph_service().initialize()
    await init_checkpointer()
    # Neither wi_personfinder nor wi_rag has a process of its own - their
    # ingestion consumers (feature-flagged off by default, see
    # FeatureFlags.personfinder_ingestion_consumer_enabled/
    # rag_ingestion_consumer_enabled) piggyback on this already-running
    # service instead of needing a new one each.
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
    rag_consumer_task = asyncio.create_task(rag_ingestion_consumer.run(stop_rag_consumer))
    rag_consumer_task.add_done_callback(log_task_exception("wi_rag_ingestion_consumer"))
    yield
    stop_personfinder_consumer.set()
    stop_rag_consumer.set()
    await personfinder_consumer_task
    await rag_consumer_task
    await close_checkpointer()
    await get_graph_service().close()
    await db_manager.close()


app = FastAPI(
    title="Wi Super Root",
    description="The LangGraph WhatsApp agent",
    version="0.2.0",
    lifespan=lifespan,
)

app.include_router(meta_whatsapp_router)
app.include_router(internal_router)


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "wi-super-root"}


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception):
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "wi_super_root.agent.server:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
