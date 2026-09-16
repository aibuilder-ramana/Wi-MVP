"""LLM Gateway - chat completions and embeddings for every other Wi service."""
import asyncio
import json
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .clients import LLMClient, OpenAIChatLLMClient, ControlPlaneWithFallbackLLMClient, get_default_client
from .clients.embeddings import get_embeddings
from .clients.llm_client import split_system_and_prompt
from .config import get_settings

settings = get_settings()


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


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatCompletionRequest(BaseModel):
    model: Optional[str] = None
    messages: List[ChatMessage]
    max_tokens: int = 400
    stream: bool = False
    response_format: Optional[Dict[str, Any]] = None


class EmbeddingsRequest(BaseModel):
    input: str | List[str]
    model: Optional[str] = None


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "llm-gateway"}


@app.get("/v1/models")
async def list_models():
    client = get_default_client()
    return {"data": [{"id": type(client).__name__, "object": "model"}]}


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    if not request.messages:
        raise HTTPException(status_code=400, detail="messages must not be empty")

    system, prompt = split_system_and_prompt(request.messages)
    client = get_default_client()

    if request.stream:
        return StreamingResponse(
            _stream_chat_completion(client, system, prompt, request.max_tokens, request.model),
            media_type="text/event-stream",
        )

    complete_kwargs: Dict[str, Any] = {}
    if request.response_format is not None and isinstance(
        client, (OpenAIChatLLMClient, ControlPlaneWithFallbackLLMClient)
    ):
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
    embeddings, model_used = await get_embeddings(inputs)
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
