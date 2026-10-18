"""Wi Demo - the simple, non-agent WhatsApp endpoint. Deliberately
separate from wi_super_root (the LangGraph agent) - this is the plain
deterministic pipeline (answer_query + Circle/Social recommendation) for
demo purposes, nothing fancy.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from wi_data_access.graphiti import get_graph_service
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.endpoint_logging import install_endpoint_logging
from wi_data_access.utils.logging import configure_logging

from .config import get_settings
from .meta_webhook import router as meta_whatsapp_router

configure_logging("wi-demo")
logger = logging.getLogger("wi_demo")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await get_graph_service().initialize()
    yield
    await get_graph_service().close()
    await db_manager.close()


app = FastAPI(
    title="Wi Demo",
    description="The simple, non-agent WhatsApp demo pipeline",
    version="0.1.0",
    lifespan=lifespan,
)

install_endpoint_logging(app, "wi-demo")
app.include_router(meta_whatsapp_router)


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "wi-demo"}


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
        "wi_demo.server:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
