"""LLM Gateway - chat completions and embeddings for every other Wi service."""
import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from .clients import LLMClient, build_client
from .clients.embeddings import get_embeddings
from .clients.llm_client import split_system_and_prompt
from .config import get_settings
from .logging_config import configure_logging

settings = get_settings()
configure_logging("llm-gateway")
logger = logging.getLogger("llm_gateway")


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(
    title="LLM Gateway",
    description="Chat completions + embeddings gateway for Wi services",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception):
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatCompletionRequest(BaseModel):
    model: Optional[str] = None
    messages: List[ChatMessage]
    max_tokens: int = 400
    stream: bool = False
    response_format: Optional[Dict[str, Any]] = None
    # BYOK / per-request override: when api_key is set, this one request
    # gets a freshly-built client using exactly these credentials instead of
    # this process's own configured default - lets a caller bring its own
    # Anthropic/OpenAI(-compatible) key and model without redeploying the
    # gateway. provider picks which; if omitted it's inferred from base_url
    # (present => "openai", since that's the only client with a
    # configurable endpoint - absent => "anthropic").
    provider: Optional[Literal["anthropic", "openai"]] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    # Optional, OpenAI-style function-tool definitions
    # (`{"type": "function", "function": {"name", "description",
    # "parameters": <json schema>}}`). Unset for every existing caller -
    # when omitted, behavior is identical to before this field existed.
    # Streaming + tools together isn't supported yet (see chat_completions).
    tools: Optional[List[Dict[str, Any]]] = None


class EmbeddingsRequest(BaseModel):
    input: str | List[str]
    model: Optional[str] = None


def _resolve_client(request: ChatCompletionRequest) -> LLMClient:
    """This process's own configured default, unless the caller brought its
    own key - then build a one-off client for just this request. See
    ChatCompletionRequest's docstring for the provider-inference rule.
    """
    if not request.api_key:
        cfg = get_settings().llm
        return build_client(cfg.provider, request.model or cfg.model, cfg.api_key, cfg.base_url)
    provider = request.provider or ("openai" if request.base_url else "anthropic")
    return build_client(provider, request.model or "", request.api_key, request.base_url or "")


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "llm-gateway"}


@app.get("/v1/models")
async def list_models():
    cfg = get_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
    return {"data": [{"id": type(client).__name__, "object": "model"}]}


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    if not request.messages:
        raise HTTPException(status_code=400, detail="messages must not be empty")

    system, prompt = split_system_and_prompt(request.messages)
    client = _resolve_client(request)

    if request.stream:
        if request.tools:
            raise HTTPException(status_code=400, detail="stream and tools cannot be used together yet")
        return StreamingResponse(
            _stream_chat_completion(client, system, prompt, request.max_tokens, request.model),
            media_type="text/event-stream",
        )

    if request.tools:
        try:
            result = await asyncio.to_thread(
                client.complete_with_tools, system, prompt, request.tools, request.max_tokens
            )
        except Exception as error:
            raise HTTPException(status_code=502, detail=str(error)) from error

        message: Dict[str, Any] = {"role": "assistant", "content": result.text or None}
        if result.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
                }
                for call in result.tool_calls
            ]
        return {
            "id": f"chatcmpl-{uuid.uuid4().hex[:24]}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": request.model or type(client).__name__,
            "choices": [
                {
                    "index": 0,
                    "message": message,
                    "finish_reason": "tool_calls" if result.tool_calls else "stop",
                }
            ],
        }

    complete_kwargs: Dict[str, Any] = {}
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
    model: Optional[str],
):
    """Bridges complete_stream()'s sync on_delta callback into an SSE stream.

    complete_stream runs in a worker thread; each delta is handed back to the
    event loop via a queue rather than blocking it. A distinct sentinel
    object marks the end of the stream, and exceptions are passed through
    the same queue, so neither can be confused with a real text delta.
    """
    loop = asyncio.get_event_loop()
    queue: asyncio.Queue = asyncio.Queue()
    completion_id = f"chatcmpl-{uuid.uuid4().hex[:24]}"
    model_name = model or type(client).__name__
    done = object()

    def on_delta(delta: str) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, delta)

    def run() -> None:
        try:
            client.complete_stream(system, prompt, on_delta, max_tokens)
        except Exception as error:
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


@app.post("/v1/embeddings")
async def create_embeddings(request: EmbeddingsRequest):
    """Real OpenAI embeddings when OPENAI_API_KEY is set, deterministic
    feature-hash fallback otherwise - see clients/embeddings.py.

    Response shape matches the OpenAI embeddings API exactly (including
    `usage`), since callers such as Graphiti's OpenAIEmbedder parse this
    with the real openai SDK, not a hand-rolled client.
    """
    inputs = request.input if isinstance(request.input, list) else [request.input]
    cfg = get_settings().llm
    embeddings, model_used = await get_embeddings(
        inputs, cfg.embedding_api_key, request.model or cfg.embedding_model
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
