"""LLM Gateway - chat completions and embeddings for every other Wi service."""
import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from llm_gateway.observability import init_error_tracking
from llm_gateway.pricing import validate as validate_credit_settings
from llm_gateway.telemetry import init_telemetry, instrument_app

from .api_docs import api_docs_kwargs
from .build_info import build_commit
from .clients import LLMClient, build_client
from .clients.embeddings import get_embeddings
from .clients.llm_client import DisallowedLLMEndpoint, split_system_and_prompt
from .config import get_settings
from .logging_config import configure_logging
from .security import install_security_headers, require_service_token
from .usage import Feature, LLMUsage

settings = get_settings()
configure_logging("llm-gateway")
init_error_tracking("llm-gateway")  # Sentry - off until SENTRY_DSN is set
init_telemetry("llm-gateway")  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
logger = logging.getLogger("llm_gateway")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    validate_credit_settings()
    yield


app = FastAPI(
    title="LLM Gateway",
    description="Chat completions + embeddings gateway for Wi services",
    version="0.1.0",
    lifespan=lifespan,
    **api_docs_kwargs(),  # /docs, /redoc, /openapi.json: development only
)
install_security_headers(app)
instrument_app(app)  # request spans, HTTP metrics, X-Request-ID

# Never called from a browser: no CORS. Every /v1/* route needs the internal
# service token (security.py) - the service must never be an open proxy to
# our LLM provider, even if it gets a public domain.


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatCompletionRequest(BaseModel):
    model: str | None = None
    # The Wi user the call is for: recorded in llm_usage, never sent to
    # the provider (llm_gateway.usage).
    user_id: uuid.UUID | None = None
    messages: list[ChatMessage]
    max_tokens: int = 400
    stream: bool = False
    response_format: dict[str, Any] | None = None
    # BYOK / per-request override: when api_key is set, this one request
    # gets a freshly-built client using exactly these credentials instead of
    # this process's own configured default - lets a caller bring its own
    # Anthropic/OpenAI(-compatible) key and model without redeploying the
    # gateway. provider picks which; if omitted it's inferred from base_url
    # (present => "openai", since that's the only client with a
    # configurable endpoint - absent => "anthropic").
    provider: Literal["anthropic", "openai"] | None = None
    api_key: str | None = None
    base_url: str | None = None


class EmbeddingsRequest(BaseModel):
    user_id: uuid.UUID | None = None
    input: str | list[str]
    model: str | None = None


def _resolve_client(request: ChatCompletionRequest) -> LLMClient:
    """This process's own configured default, unless the caller brought its
    own key - then build a one-off client for just this request. See
    ChatCompletionRequest's docstring for the provider-inference rule.
    """
    usage = LLMUsage(Feature.GATEWAY_API, request.user_id)
    if not request.api_key:
        cfg = get_settings().llm
        return build_client(cfg.provider, request.model or cfg.model, cfg.api_key, cfg.base_url, usage=usage)
    provider = request.provider or ("openai" if request.base_url else "anthropic")
    # build_client refuses a base_url outside LLM_ALLOWED_BASE_URLS (ZDR).
    return build_client(provider, request.model or "", request.api_key, request.base_url or "", usage=usage)


@app.get("/health", response_model=None)
async def health_check() -> dict[str, object]:
    return {"status": "healthy", "service": "llm-gateway", "commit": build_commit()}


@app.get("/v1/models", dependencies=[Depends(require_service_token)], response_model=None)
async def list_models() -> dict[str, object]:
    cfg = get_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.GATEWAY_API))
    return {"data": [{"id": type(client).__name__, "object": "model"}]}


@app.post("/v1/chat/completions", dependencies=[Depends(require_service_token)], response_model=None)
async def chat_completions(request: ChatCompletionRequest) -> StreamingResponse | dict[str, object]:
    if not request.messages:
        raise HTTPException(status_code=400, detail="messages must not be empty")

    system, prompt = split_system_and_prompt(request.messages)
    try:
        client = _resolve_client(request)
    except DisallowedLLMEndpoint as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    if request.stream:
        return StreamingResponse(
            _stream_chat_completion(client, system, prompt, request.max_tokens, request.model),
            media_type="text/event-stream",
        )

    complete_kwargs: dict[str, Any] = {}
    if request.response_format is not None:
        complete_kwargs["response_format"] = request.response_format

    try:
        text = await asyncio.to_thread(
            client.complete, system, prompt, request.max_tokens, **complete_kwargs
        )
    except Exception as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    return {
        "id": f"chatcmpl-{uuid.uuid4().hex[:24]}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": request.model or type(client).__name__,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
    }


async def _stream_chat_completion(
    client: LLMClient,
    system: str,
    prompt: str,
    max_tokens: int,
    model: str | None,
) -> AsyncIterator[str]:
    """Bridges complete_stream()'s sync on_delta callback into an SSE stream.

    complete_stream runs in a worker thread; each delta is handed back to the
    event loop via a queue rather than blocking it. A distinct sentinel
    object marks the end of the stream, and exceptions are passed through
    the same queue, so neither can be confused with a real text delta.
    """
    loop = asyncio.get_event_loop()
    # Text deltas (str), an Exception from the worker, or the `done` sentinel.
    queue: asyncio.Queue[object] = asyncio.Queue()
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    model_name = model or type(client).__name__
    done = object()

    def on_delta(delta: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, delta)

    def run() -> None:
        try:
            client.complete_stream(system, prompt, on_delta, max_tokens)
        except Exception as error:  # noqa: BLE001 - handed to the async side, which raises it
            loop.call_soon_threadsafe(queue.put_nowait, error)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, done)

    loop.run_in_executor(None, run)

    while True:
        item = await queue.get()
        if item is done:
            break
        if isinstance(item, Exception):
            yield f"data: {json.dumps({'error': {'message': str(item)}})}\n\n"
            return
        chunk = {
            "id": completion_id,
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": model_name,
            "choices": [{"index": 0, "delta": {"content": item}, "finish_reason": None}],
        }
        yield f"data: {json.dumps(chunk)}\n\n"

    yield "data: [DONE]\n\n"


@app.post("/v1/embeddings", dependencies=[Depends(require_service_token)], response_model=None)
async def create_embeddings(request: EmbeddingsRequest) -> dict[str, object]:
    """Real OpenAI embeddings when OPENAI_API_KEY is set, deterministic
    feature-hash fallback otherwise - see clients/embeddings.py.

    Response shape matches the OpenAI embeddings API exactly (including
    `usage`), since callers such as Graphiti's OpenAIEmbedder parse this
    with the real openai SDK, not a hand-rolled client.
    """
    inputs = request.input if isinstance(request.input, list) else [request.input]
    cfg = get_settings().llm
    embeddings, model_used = await get_embeddings(
        inputs, cfg.embedding_api_key, request.model or cfg.embedding_model,
        usage=LLMUsage(Feature.GATEWAY_API, request.user_id),
    )
    data = [
        {"object": "embedding", "index": i, "embedding": embedding}
        for i, embedding in enumerate(embeddings)
    ]
    token_estimate = sum(len(text.split()) for text in inputs)
    return {
        "object": "list",
        "data": data,
        "model": model_used,
        "usage": {"prompt_tokens": token_estimate, "total_tokens": token_estimate},
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "llm_gateway.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
