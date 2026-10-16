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
explicitly from its own config (see wi_data_access.config.LLMConfig,
wi_super_root.config.LLMConfig) and passes them in - see build_client().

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

import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    """One tool invocation the model decided to make. `arguments` is
    already-parsed (not the raw JSON string some SDKs hand back) so every
    caller gets the same shape regardless of provider.
    """

    id: str
    name: str
    arguments: dict


@dataclass
class ToolCompletionResult:
    """complete_with_tools()'s return - `text` is the model's reply text
    (often empty when the model chose to call a tool instead of answering
    directly), `tool_calls` is what it decided to invoke, if anything.
    """

    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLMClient(ABC):
    @abstractmethod
    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict | None = None,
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

    def complete_with_tools(
        self,
        system: str,
        user_prompt: str,
        tools: list[dict],
        max_tokens: int = 400,
    ) -> ToolCompletionResult:
        """Tool-calling counterpart to complete(): `tools` is a list of
        OpenAI-style function-tool definitions
        (`{"type": "function", "function": {"name", "description",
        "parameters": <json schema>}}`) - the one shape every caller builds,
        converted internally per-provider since Anthropic's native tool
        format differs.

        Default implementation has no real tool-calling: it ignores `tools`
        and just answers normally, same "every client satisfies the
        interface uniformly" fallback complete_stream() already uses above.
        Only AnthropicLLMClient and OpenAIChatLLMClient override this with
        a real implementation; OfflineTemplateLLMClient gets this for free.
        """
        return ToolCompletionResult(text=self.complete(system, user_prompt, max_tokens))


class OfflineTemplateLLMClient(LLMClient):
    """Deterministic, offline responder — no network, no API key required."""

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict | None = None,
        temperature: float | None = None,
    ) -> str:
        return (
            "Here's a quick look based on what you asked.\n"
            "• I put together a plausible summary for this request\n"
            "• Connect a real model (set ANTHROPIC_API_KEY) for live answers\n"
            "• No backend is configured for this gateway right now"
        )


def _openai_tool_to_anthropic(tool: dict) -> dict:
    """Converts one OpenAI-style function-tool definition to Anthropic's
    native tool shape. Every caller builds the OpenAI shape (it's what
    main.py's ChatCompletionRequest.tools accepts) since that's already
    this gateway's existing convention for provider-shaped params (see
    response_format) - only AnthropicLLMClient needs to translate it.
    """
    fn = tool["function"]
    return {
        "name": fn["name"],
        "description": fn.get("description", ""),
        "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
    }


def _fold_response_format_into_system(system: str, response_format: dict | None) -> str:
    """Turns an OpenAI-style `response_format` into a plain-language
    instruction for a backend with no native JSON mode (AnthropicLLMClient -
    the Messages API it calls has no response_format param; OpenAIChatLLMClient
    forwards it straight through instead, since a real/OpenAI-compatible
    chat completions API supports it natively).

    Deliberately just "JSON only, no prose" - not a raw schema dump. See
    wi_data_access/graphiti/llm_adapter.py's _example_instance() docstring:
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

    def __init__(self, model: str, api_key: str):
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key)
        self._model = model

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict | None = None,
        temperature: float | None = None,
    ) -> str:
        kwargs = {}
        if temperature is not None:
            kwargs["temperature"] = temperature
        response = self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=_fold_response_format_into_system(system, response_format),
            messages=[{"role": "user", "content": user_prompt}],
            **kwargs,
        )
        return "".join(block.text for block in response.content if block.type == "text")

    def complete_with_tools(
        self,
        system: str,
        user_prompt: str,
        tools: list[dict],
        max_tokens: int = 400,
    ) -> ToolCompletionResult:
        response = self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user_prompt}],
            tools=[_openai_tool_to_anthropic(t) for t in tools],
        )
        text = "".join(block.text for block in response.content if block.type == "text")
        calls = [
            ToolCall(id=block.id, name=block.name, arguments=block.input)
            for block in response.content
            if block.type == "tool_use"
        ]
        return ToolCompletionResult(text=text, tool_calls=calls)


class OpenAIChatLLMClient(LLMClient):
    """Calls any OpenAI-compatible chat completions API - real OpenAI, or a
    self-hosted model via `base_url` (e.g. a GPU rented on vast.ai running
    vLLM/text-generation-inference with an OpenAI-compatible server).

    Supports response_format so callers wanting structured/JSON output (e.g.
    Graphiti's OpenAIGenericClient) get it enforced API-side rather than
    just prompted for.
    """

    def __init__(self, model: str, api_key: str, base_url: str | None = None):
        import openai

        self._client = openai.OpenAI(api_key=api_key, base_url=base_url or None)
        self._model = model

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict | None = None,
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
        response_format: dict | None,
        temperature: float | None,
    ) -> str:
        kwargs = {}
        if response_format:
            kwargs["response_format"] = response_format
        if temperature is not None:
            kwargs["temperature"] = temperature
        response = self._client.chat.completions.create(
            model=self._model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt},
            ],
            **kwargs,
        )
        return response.choices[0].message.content or ""

    def complete_with_tools(
        self,
        system: str,
        user_prompt: str,
        tools: list[dict],
        max_tokens: int = 400,
    ) -> ToolCompletionResult:
        if _openai_concurrency_semaphore is None:
            return self._complete_with_tools(system, user_prompt, tools, max_tokens)
        with _openai_concurrency_semaphore:
            return self._complete_with_tools(system, user_prompt, tools, max_tokens)

    def _complete_with_tools(
        self,
        system: str,
        user_prompt: str,
        tools: list[dict],
        max_tokens: int,
    ) -> ToolCompletionResult:
        import json

        response = self._client.chat.completions.create(
            model=self._model,
            max_tokens=max_tokens,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt},
            ],
            tools=tools,
        )
        message = response.choices[0].message
        calls = [
            ToolCall(id=tc.id, name=tc.function.name, arguments=json.loads(tc.function.arguments or "{}"))
            for tc in (message.tool_calls or [])
        ]
        return ToolCompletionResult(text=message.content or "", tool_calls=calls)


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


def build_client(provider: str, model: str = "", api_key: str = "", base_url: str = "") -> LLMClient:
    """Pure factory - the caller resolves provider/model/api_key from its
    own config and passes them explicitly; nothing here reads an
    environment variable or picks a default on its own.
    """
    if provider == "anthropic":
        return AnthropicLLMClient(model=model, api_key=api_key)
    if provider == "openai":
        return OpenAIChatLLMClient(model=model, api_key=api_key, base_url=base_url or None)
    return OfflineTemplateLLMClient()


def split_system_and_prompt(messages) -> tuple[str, str]:
    """Collapse a messages list (anything with .role/.content per item -
    Pydantic's ChatMessage in ../main.py, Graphiti's own Message class in
    wi_data_access.graphiti's adapters) into (system, prompt) - the shape
    every LLMClient.complete() here accepts (single-turn: one system
    string, one user string, no multi-turn history within the client
    itself).
    """
    system = "\n".join(m.content for m in messages if m.role == "system")
    prompt = "\n".join(f"{m.role}: {m.content}" for m in messages if m.role != "system")
    return system, prompt
