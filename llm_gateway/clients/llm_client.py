"""Pluggable backend for the LLM gateway's chat completions.

This module holds no opinion about which provider, model, or key is
"the default" - every client class takes them as explicit constructor
arguments, and `build_client()` is a pure factory: given a provider name
plus model/key/base_url, it returns the matching client. Nothing here reads
an environment variable or guesses a provider from which of several
possible keys happens to be set - that ambient guessing used to live here
(Anthropic-if-set, else OpenAI-if-set, else offline) and caused a real
mix-up: a leftover LLM_GATEWAY_MODEL="claude-opus-5" value was assumed to
mean Anthropic was active, when ANTHROPIC_API_KEY had never actually been
set anywhere and every real call was silently going to OpenAI's
gpt-4o-mini instead. Each service now resolves its own provider/model/key
explicitly from its own config (see wi_common.config.LLMConfig,
wi_rag.answer.config.LLMConfig, wi_super_root.config.AgentConfig) and passes them in - see build_client().

`OfflineTemplateLLMClient` is a deterministic, no-network fallback for when
a caller explicitly has no provider configured.

`AnthropicLLMClient` calls the real Anthropic Messages API. `OpenAIChatLLMClient`
calls any OpenAI-compatible chat completions API - real OpenAI, or a
self-hosted model via a custom `base_url` (e.g. a GPU rented on vast.ai
running vLLM/text-generation-inference with an OpenAI-compatible server).

The old `BridgeLLMClient`/`ControlPlaneLLMClient`/`ControlPlaneWithFallbackLLMClient`
(relaying to a paired desktop bridge running a local model via Wi-Bridge or
the Wi Control Plane) have been removed. Real, measured problems with that
path - qwen3:32b echoing raw JSON Schema back as its "answer", 48.8s-599.3s
per call, a silent-fallback bug that once wrote placeholder text into the
graph as if it were real email content - are recorded in ARCHITECTURE.md's
"LLM/embeddings backend" section for anyone wondering why it's gone.
"""

import asyncio
import contextlib
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from contextlib import contextmanager
from typing import Any, Protocol

from opentelemetry.trace import Span, SpanKind

from .. import budget
from ..telemetry import get_meter, get_tracer
from ..usage import LLMUsage

_tracer = get_tracer("wi.llm")


@contextmanager
def llm_span(operation: str, provider: str, model: str, usage: LLMUsage) -> Iterator[Span]:
    """One client span per provider call, with OpenTelemetry's gen_ai
    attributes plus who it was for. No prompt or reply text, ever."""
    with _tracer.start_as_current_span(f"{operation} {model}", kind=SpanKind.CLIENT) as span:
        span.set_attribute("gen_ai.operation.name", operation)
        span.set_attribute("gen_ai.system", provider)
        span.set_attribute("gen_ai.request.model", model)
        span.set_attribute("wi.feature", usage.feature.value)
        if usage.user_id:
            span.set_attribute("wi.user_id", str(usage.user_id))
        yield span


class LLMClient(ABC):
    @abstractmethod
    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> str:
        """Return the assistant's reply text for a single-turn request.

        `response_format` is an optional OpenAI-style dict (e.g.
        `{"type": "json_object"}`). A client with a native JSON mode (
        OpenAIChatLLMClient) forwards it straight to the API; one without
        (AnthropicLLMClient) folds it into a plain-language instruction
        instead - see `_fold_response_format_into_system`.

        `temperature` is optional and provider-default when omitted (None) -
        pass a low value for a task that should behave the same way given
        the same input (e.g. answering strictly from supplied facts), where
        the provider default was observed giving a materially different
        answer (including a wrong "I don't know") across identical calls.
        """

    async def acomplete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> str:
        """complete() for async callers. The real clients override this with
        the provider's async SDK, so no thread is held while the model
        answers; this default (e.g. the offline client) runs complete() in
        a worker thread."""
        return await asyncio.to_thread(self.complete, system, user_prompt, max_tokens, response_format, temperature)

    def complete_stream(
        self,
        system: str,
        user_prompt: str,
        on_delta: Callable[[str], None],
        max_tokens: int = 400,
    ) -> str:
        """Streaming counterpart to complete(): calls `on_delta` zero or more
        times as the reply arrives, then returns the full text — same as
        complete()'s return value. Default implementation has no real
        incremental streaming: it just calls complete() and invokes
        `on_delta` once with the whole reply, so every client satisfies this
        interface uniformly.
        """
        text = self.complete(system, user_prompt, max_tokens)
        if text:
            on_delta(text)
        return text


class OfflineTemplateLLMClient(LLMClient):
    """Deterministic, offline responder — no network, no API key required."""

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> str:
        return (
            "Here's a quick look based on what you asked.\n"
            "• I put together a plausible summary for this request\n"
            "• Connect a real model (set ANTHROPIC_API_KEY) for live answers\n"
            "• No backend is configured for this gateway right now"
        )


def _fold_response_format_into_system(system: str, response_format: dict[str, Any] | None) -> str:
    """Turns an OpenAI-style `response_format` into a plain-language
    instruction for a backend with no native JSON mode (AnthropicLLMClient -
    the Messages API it calls has no response_format param; OpenAIChatLLMClient
    forwards it straight through instead, since a real/OpenAI-compatible
    chat completions API supports it natively).

    Deliberately just "JSON only, no prose" - not a raw schema dump. See
    wi_consumers/wi_rag/graph/llm_adapter.py's _example_instance() docstring:
    qwen3:32b, tested directly against this codebase's real extraction
    prompts, reproducibly echoed a raw JSON Schema back as its "answer"
    instead of data shaped by it. Callers that need a specific shape (not
    just "valid JSON") already fold an example instance into the prompt
    themselves, same as that adapter does - this only guarantees the model
    isn't producing free-text prose that isn't JSON at all.
    """
    if not response_format or response_format.get("type") not in ("json_object", "json_schema"):
        return system
    instruction = (
        "Respond with valid JSON only - a single JSON object, no markdown "
        "code fences, no explanation text before or after it."
    )
    return f"{system}\n\n{instruction}" if system else instruction


class AnthropicLLMClient(LLMClient):
    """Calls the real Anthropic Messages API. See skills/claude-api for SDK details."""

    def __init__(self, model: str, api_key: str, *, usage: LLMUsage):
        self._client = _sdk("anthropic", api_key, None, sync=True)
        self._api_key = api_key
        self._model = model
        self._usage = usage

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> str:
        kwargs: dict[str, Any] = {}
        if temperature is not None:
            kwargs["temperature"] = temperature
        budget.ensure_within_budget()
        with llm_span("chat", "anthropic", self._model, self._usage):
            response = self._client.messages.create(
                model=self._model,
                max_tokens=max_tokens,
                system=_fold_response_format_into_system(system, response_format),
                messages=[{"role": "user", "content": user_prompt}],
                **kwargs,
            )
            usage = getattr(response, "usage", None)
            if usage is not None:
                budget.record_usage(self._model, usage.input_tokens, usage.output_tokens, usage=self._usage)
        return "".join(block.text for block in response.content if block.type == "text")

    async def acomplete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> str:
        kwargs: dict[str, Any] = {}
        if temperature is not None:
            kwargs["temperature"] = temperature
        await asyncio.to_thread(budget.ensure_within_budget)       # a quick Postgres read
        with llm_span("chat", "anthropic", self._model, self._usage), _timed("anthropic", self._model, self._usage):
            response = await _sdk("anthropic", self._api_key, None, sync=False).messages.create(
                model=self._model,
                max_tokens=max_tokens,
                system=_fold_response_format_into_system(system, response_format),
                messages=[{"role": "user", "content": user_prompt}],
                **kwargs,
            )
            usage = getattr(response, "usage", None)
            if usage is not None:
                await asyncio.to_thread(
                    budget.record_usage, self._model, usage.input_tokens, usage.output_tokens, usage=self._usage,
                )
        return "".join(block.text for block in response.content if block.type == "text")


class OpenAIChatLLMClient(LLMClient):
    """Calls any OpenAI-compatible chat completions API - real OpenAI, or a
    self-hosted model via `base_url` (e.g. a GPU rented on vast.ai running
    vLLM/text-generation-inference with an OpenAI-compatible server).

    Supports response_format so callers wanting structured/JSON output (e.g.
    Graphiti's OpenAIGenericClient) get it enforced API-side rather than
    just prompted for.

    `reasoning_effort` is for OpenAI's reasoning models (e.g. gpt-6-luna,
    whose default effort is "medium"; "none" answers with no reasoning
    tokens). When it is set, the request sends it and uses
    max_completion_tokens, which those models require instead of
    max_tokens. Unset (the default), the request is exactly as before - so
    OpenAI-compatible self-hosted servers that don't know these parameters
    keep working.
    """

    def __init__(self, model: str, api_key: str, base_url: str | None = None, *, usage: LLMUsage,
                 reasoning_effort: str | None = None):
        self._client = _sdk("openai", api_key, base_url or None, sync=True)
        self._api_key, self._base_url = api_key, base_url or None
        self._model = model
        self._usage = usage
        self._reasoning_effort = reasoning_effort

    def _limits(self, max_tokens: int) -> dict[str, Any]:
        # getattr: some tests build the client without __init__.
        effort = getattr(self, "_reasoning_effort", None)
        if effort is None:
            return {"max_tokens": max_tokens}
        return {"max_completion_tokens": max_tokens, "reasoning_effort": effort}

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> str:
        if _openai_concurrency_semaphore is None:
            return self._complete(system, user_prompt, max_tokens, response_format, temperature)
        with _openai_concurrency_semaphore:
            return self._complete(system, user_prompt, max_tokens, response_format, temperature)

    def _complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int,
        response_format: dict[str, Any] | None,
        temperature: float | None,
    ) -> str:
        kwargs: dict[str, Any] = {}
        if response_format:
            kwargs["response_format"] = response_format
        if temperature is not None:
            kwargs["temperature"] = temperature
        budget.ensure_within_budget()
        with llm_span("chat", "openai", self._model, self._usage):
            response = self._client.chat.completions.create(
                model=self._model,
                **self._limits(max_tokens),
                **OPENAI_ZDR_KWARGS,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user_prompt},
                ],
                **kwargs,
            )
            usage = getattr(response, "usage", None)
            if usage is not None:
                budget.record_usage(
                    getattr(response, "model", "") or self._model, usage.prompt_tokens, usage.completion_tokens,
                    usage=self._usage,
                )
        return response.choices[0].message.content or ""

    async def acomplete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict[str, Any] | None = None,
        temperature: float | None = None,
    ) -> str:
        kwargs: dict[str, Any] = {}
        if response_format:
            kwargs["response_format"] = response_format
        if temperature is not None:
            kwargs["temperature"] = temperature
        await asyncio.to_thread(budget.ensure_within_budget)       # a quick Postgres read
        async with _async_openai_slot():
            with llm_span("chat", "openai", self._model, self._usage), _timed("openai", self._model, self._usage):
                response = await _sdk("openai", self._api_key, self._base_url, sync=False).chat.completions.create(
                    model=self._model,
                    **self._limits(max_tokens),
                    **OPENAI_ZDR_KWARGS,
                    messages=[
                        {"role": "system", "content": system},
                        {"role": "user", "content": user_prompt},
                    ],
                    **kwargs,
                )
                usage = getattr(response, "usage", None)
                if usage is not None:
                    await asyncio.to_thread(
                        budget.record_usage, getattr(response, "model", "") or self._model,
                        usage.prompt_tokens, usage.completion_tokens, usage=self._usage,
                    )
        return response.choices[0].message.content or ""


# A single self-hosted GPU instance (e.g. one vast.ai rental running
# vLLM/text-generation-inference) has real, finite concurrency headroom -
# nowhere near a hosted API's autoscaling. OPENAI_MAX_CONCURRENT caps how
# many requests this process sends at once; unset (the default) means no
# cap, since real OpenAI's cloud API needs no self-imposed limit from us.
# complete() always runs inside a worker thread already (every caller
# wraps it in asyncio.to_thread), so blocking here on a threading.Semaphore
# - not an asyncio one - is safe and doesn't stall the event loop.
import os

_openai_max_concurrent = int(os.environ.get("OPENAI_MAX_CONCURRENT", "0"))
_openai_concurrency_semaphore = (
    threading.Semaphore(_openai_max_concurrent) if _openai_max_concurrent > 0 else None
)
# The same cap for acomplete(), which runs on the event loop instead.
_async_semaphore: asyncio.Semaphore | None = None


@contextlib.asynccontextmanager
async def _async_openai_slot() -> AsyncIterator[None]:
    global _async_semaphore
    if _openai_max_concurrent <= 0:
        yield
        return
    if _async_semaphore is None:
        _async_semaphore = asyncio.Semaphore(_openai_max_concurrent)
    async with _async_semaphore:
        yield


# One SDK client per (provider, key, base_url, sync/async) for the whole
# process. Building one loads TLS certificates and opens a connection pool;
# build_client() is called for every request, and used to build a fresh SDK
# client each time - on the event loop, which blocked it - and threw the
# connections away after one call.
_sdk_clients: dict[tuple[str, str, str | None, bool], Any] = {}
_sdk_lock = threading.Lock()


def _sdk(provider: str, api_key: str, base_url: str | None, *, sync: bool) -> Any:
    key = (provider, api_key, base_url, sync)
    client = _sdk_clients.get(key)
    if client is None:
        with _sdk_lock:
            client = _sdk_clients.get(key)
            if client is None:
                if provider == "anthropic":
                    import anthropic

                    client = anthropic.Anthropic(api_key=api_key) if sync else anthropic.AsyncAnthropic(api_key=api_key)
                else:
                    import openai

                    client = (openai.OpenAI if sync else openai.AsyncOpenAI)(api_key=api_key, base_url=base_url)
                _sdk_clients[key] = client
    return client


_meter = get_meter("wi.llm")
_call_duration = _meter.create_histogram(
    "wi.llm.call.duration", unit="s", description="Time for one model call, by feature, model and how it was made",
)


@contextlib.contextmanager
def _timed(provider: str, model: str, usage: LLMUsage) -> Iterator[None]:
    started = time.monotonic()
    try:
        yield
    finally:
        _call_duration.record(time.monotonic() - started, {
            "feature": usage.feature.value, "model": model or "unknown", "provider": provider, "mode": "async",
        })


async def acomplete(  # noqa: PLR0913 - complete()'s own arguments, plus the client
    client: Any, system: str, user_prompt: str, max_tokens: int = 400,
    response_format: dict[str, Any] | None = None, temperature: float | None = None,
) -> str:
    """Await one model call without holding a worker thread while the model
    answers. Every async caller uses this instead of
    asyncio.to_thread(client.complete, ...): real clients answer through
    their async SDK; anything with only complete() (a test fake) runs it in
    a thread as before."""
    method = getattr(client, "acomplete", None)
    if method is not None and asyncio.iscoroutinefunction(method):
        return str(await method(system, user_prompt, max_tokens, response_format, temperature))
    return str(await asyncio.to_thread(client.complete, system, user_prompt, max_tokens, response_format, temperature))



class TranscriptionUnavailable(RuntimeError):
    """The configured provider has no speech-to-text (only OpenAI does here)."""


async def atranscribe(  # noqa: PLR0913 - the audio, its name and type, and the provider settings
    audio: bytes, filename: str, content_type: str, *,
    provider: str, model: str, api_key: str, base_url: str = "", usage: LLMUsage,
) -> str:
    """Speech to text (OpenAI /audio/transcriptions), with the same guards as
    every other model call: the ZDR endpoint allowlist, the daily budget
    check, the async concurrency cap, a span and duration metric, and the
    tokens the provider reports (audio in, text out) recorded against the
    caller's usage. The audio is sent and forgotten: nothing is stored."""
    if provider != "openai":
        raise TranscriptionUnavailable(f"no speech-to-text for provider {provider!r}")
    check_base_url(base_url)
    await asyncio.to_thread(budget.ensure_within_budget)
    async with _async_openai_slot():
        with llm_span("transcribe", "openai", model, usage), _timed("openai", model, usage):
            response = await _sdk("openai", api_key, base_url or None, sync=False).audio.transcriptions.create(
                model=model, file=(filename, audio, content_type),
            )
            tokens = getattr(response, "usage", None)
            if tokens is not None and getattr(tokens, "input_tokens", None) is not None:
                await asyncio.to_thread(
                    budget.record_usage, model, tokens.input_tokens, tokens.output_tokens or 0, usage=usage,
                )
    return str(getattr(response, "text", "") or "").strip()

# --- Zero data retention (ZDR) policy -------------------------------------
# Every LLM call in Wi goes through build_client (the gateway's HTTP API and
# every in-process caller), so this is the one place the policy is enforced:
#   - OpenAI requests are sent with store=False: nothing is kept for
#     OpenAI's stored-completions/evals features. Organization-level ZDR
#     itself is an agreement with OpenAI, enabled on the account.
#   - Email content may only go to an approved endpoint: the provider's own
#     API, or a base_url listed in LLM_ALLOWED_BASE_URLS (comma-separated).
#     A caller-supplied base_url to anywhere else is refused.
OPENAI_ZDR_KWARGS: dict[str, Any] = {"store": False}


def _allowed_base_urls() -> set[str]:
    raw = os.environ.get("LLM_ALLOWED_BASE_URLS", "")
    return {url.strip().rstrip("/") for url in raw.split(",") if url.strip()}


class DisallowedLLMEndpoint(ValueError):
    pass


def check_base_url(base_url: str) -> None:
    if base_url and base_url.rstrip("/") not in _allowed_base_urls():
        raise DisallowedLLMEndpoint(
            "LLM base_url is not in LLM_ALLOWED_BASE_URLS - user data may only go to approved endpoints"
        )


def build_client(  # noqa: PLR0913 - provider settings, plus usage and the optional reasoning effort
    provider: str, model: str = "", api_key: str = "", base_url: str = "", *, usage: LLMUsage,
    reasoning_effort: str | None = None,
) -> LLMClient:
    """Pure factory - the caller resolves provider/model/api_key from its
    own config and passes them explicitly, along with who and what the
    calls are for (usage: see llm_gateway.usage). Enforces the ZDR
    endpoint allowlist above (check_base_url). `reasoning_effort` only
    applies to OpenAI (see OpenAIChatLLMClient).
    """
    check_base_url(base_url)
    if provider == "anthropic":
        return AnthropicLLMClient(model=model, api_key=api_key, usage=usage)
    if provider == "openai":
        return OpenAIChatLLMClient(model=model, api_key=api_key, base_url=base_url or None, usage=usage,
                                   reasoning_effort=reasoning_effort)
    return OfflineTemplateLLMClient()


class ChatTurn(Protocol):
    """One message in a chat: anything with a role and text content."""

    @property
    def role(self) -> str: ...

    @property
    def content(self) -> str: ...


def split_system_and_prompt(messages: Iterable[ChatTurn]) -> tuple[str, str]:
    """Collapse a messages list (anything with .role/.content per item -
    Pydantic's ChatMessage in ../main.py, Graphiti's own Message class in
    wi_rag.graph's adapters) into (system, prompt) - the shape
    every LLMClient.complete() here accepts (single-turn: one system
    string, one user string, no multi-turn history within the client
    itself).
    """
    system = "\n".join(m.content for m in messages if m.role == "system")
    prompt = "\n".join(f"{m.role}: {m.content}" for m in messages if m.role != "system")
    return system, prompt
