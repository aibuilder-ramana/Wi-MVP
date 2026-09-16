"""Pluggable backend for the LLM gateway's chat completions.

Ported from applications/wi_agent/wi_agent/llm_client.py (the old on-device
app's LLM call surface) - the backend selection logic is unchanged, only the
call site moved: instead of Kotlin calling into this module directly via
Chaquopy, llm-gateway's HTTP endpoints (see ../main.py) call it on behalf of
every other Wi service.

`OfflineTemplateLLMClient` is a deterministic, no-network fallback.
`AnthropicLLMClient` calls the real Anthropic Messages API (env var
`ANTHROPIC_API_KEY`, model overridable via `LLM_GATEWAY_MODEL`, default
`claude-opus-5`).

`BridgeLLMClient` and `ControlPlaneLLMClient` call out to the Wi-Bridge relay
and the Wi Control Plane (https://connect.getwi.app) respectively - both
relay to a paired desktop bridge running the actual model (see
wi-control-plane/server/personal-ai-computer/service.js's `askViaHttp` for
the wire contract). These predate llm-gateway and are kept as pluggable
options; `get_default_client()` still prefers them over Anthropic when
configured, same precedence as the original.
"""

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator


class LLMClient(ABC):
    @abstractmethod
    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        temperature: float | None = None,
    ) -> str:
        """Return the assistant's reply text for a single-turn request.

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
        interface uniformly. Override where a client actually can stream
        (currently only ControlPlaneLLMClient).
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
        temperature: float | None = None,
    ) -> str:
        return (
            "Here's a quick look based on what you asked.\n"
            "• I put together a plausible summary for this request\n"
            "• Connect a real model (set ANTHROPIC_API_KEY) for live answers\n"
            "• No backend is configured for this gateway right now"
        )


class AnthropicLLMClient(LLMClient):
    """Calls the real Anthropic Messages API. See skills/claude-api for SDK details."""

    def __init__(self, model: str | None = None):
        import anthropic

        self._client = anthropic.Anthropic()
        self._model = model or os.environ.get("LLM_GATEWAY_MODEL", "claude-opus-5")

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        temperature: float | None = None,
    ) -> str:
        kwargs = {}
        if temperature is not None:
            kwargs["temperature"] = temperature
        response = self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user_prompt}],
            **kwargs,
        )
        return "".join(block.text for block in response.content if block.type == "text")


class OpenAIChatLLMClient(LLMClient):
    """Calls the real OpenAI chat completions API - a second real-model option
    alongside AnthropicLLMClient, selected by get_default_client() when only
    OPENAI_API_KEY is set. Supports response_format so callers wanting
    structured/JSON output (e.g. Graphiti's OpenAIGenericClient) get it
    enforced API-side rather than just prompted for.
    """

    def __init__(self, model: str | None = None):
        import openai

        self._client = openai.OpenAI()
        # Deliberately its own env var, not a fallback to LLM_GATEWAY_MODEL -
        # that one's documented default is "claude-opus-5" (an Anthropic
        # model id), so sharing it here silently sends OpenAI a model name
        # that doesn't exist on OpenAI's API the moment LLM_GATEWAY_MODEL is
        # set for Anthropic but no ANTHROPIC_API_KEY is configured, causing
        # get_default_client() to fall back to this class instead - every
        # completion then 404s.
        self._model = model or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict | None = None,
        temperature: float | None = None,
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


class BridgeLLMClient(LLMClient):
    """Calls the one shared hosted LLM through a Wi-Bridge relay's `/v1/ask`.

    No per-user auth: every caller hits the same relay, which forwards to
    the one paired desktop bridge. See ../../../services/wi-relay/README.md
    in the Wi-Bridge repo for the wire protocol.
    """

    def __init__(self, bridge_url: str | None = None, timeout_s: float | None = None):
        base_url = (bridge_url or os.environ.get("WI_BRIDGE_URL", "")).strip().rstrip("/")
        if not base_url:
            raise ValueError("WI_BRIDGE_URL is not set.")
        self._ask_url = base_url if base_url.endswith("/v1/ask") else f"{base_url}/v1/ask"
        self._timeout_s = timeout_s or float(os.environ.get("WI_BRIDGE_TIMEOUT_S", "60"))

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        temperature: float | None = None,
    ) -> str:
        # temperature is accepted for interface consistency but has nowhere
        # to go - the wire protocol (see module docstring) carries no such
        # field; the paired desktop's own model decides.
        body = json.dumps({
            "prompt": user_prompt,
            "system": system,
            "timeoutMs": int(self._timeout_s * 1000),
        }).encode("utf-8")
        request = urllib.request.Request(
            self._ask_url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s + 5) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError) as error:
            raise RuntimeError(f"Could not reach the Wi bridge: {error}") from error

        if not result.get("success"):
            raise RuntimeError(result.get("message") or "The Wi bridge could not answer that.")
        return str(result.get("text", ""))


def _fold_response_format_into_system(system: str, response_format: dict | None) -> str:
    """Turns an OpenAI-style `response_format` into a plain-language
    instruction for backends with no native JSON mode (the paired desktop
    bridge's local model, reached via ControlPlaneLLMClient/BridgeLLMClient).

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


def _iter_sse_events(response) -> Iterator[tuple[str, str]]:
    """Yields (event, data) pairs from a `text/event-stream` HTTP response.

    `response` just needs to be line-iterable (urllib's HTTPResponse is —
    each `readline()` blocks for more socket data rather than buffering the
    whole body, which is what makes this a real incremental read, not a
    read-then-replay). Minimal by design: only the `event:`/`data:` fields
    wi-control-plane's /ask/stream actually sends (see routes.js) — no id/
    retry support, since nothing here needs reconnect-and-resume semantics.
    """
    event_name = "message"
    data_lines: list[str] = []
    for raw_line in response:
        line = raw_line.decode("utf-8").rstrip("\r\n")
        if line == "":
            if data_lines:
                yield event_name, "\n".join(data_lines)
            event_name = "message"
            data_lines = []
            continue
        if line.startswith("event:"):
            event_name = line[len("event:"):].strip()
        elif line.startswith("data:"):
            data_lines.append(line[len("data:"):].strip())
    if data_lines:
        yield event_name, "\n".join(data_lines)


class ControlPlaneLLMClient(LLMClient):
    """Calls the shared hosted LLM through the real Wi Control Plane.

    Speaks the same `AI_TEST_REQUEST`/`AI_TEST_RESPONSE`/`AI_TEST_ERROR`
    protocol wi-desktop-bridge's WebSocket client uses, but via the control
    plane's stateless HTTP counterpart (`POST /v1/pairs/{pairId}/ask`) — no
    socket held open on this side; the control plane holds the live
    connection to the paired desktop bridge and relays through. See
    wi-control-plane/server/personal-ai-computer/service.js's `askViaHttp`
    and README.md for the wire contract.
    """

    def __init__(
        self,
        base_url: str | None = None,
        pair_id: str | None = None,
        mobile_token: str | None = None,
        timeout_s: float | None = None,
    ):
        self._base = (base_url or os.environ.get("WI_CONTROL_PLANE_URL", "")).strip().rstrip("/")
        self._pair_id = (pair_id or os.environ.get("WI_CONTROL_PLANE_PAIR_ID", "")).strip()
        self._token = (mobile_token or os.environ.get("WI_CONTROL_PLANE_MOBILE_TOKEN", "")).strip()
        if not (self._base and self._pair_id and self._token):
            raise ValueError(
                "WI_CONTROL_PLANE_URL / WI_CONTROL_PLANE_PAIR_ID / "
                "WI_CONTROL_PLANE_MOBILE_TOKEN are not fully set."
            )
        self._timeout_s = timeout_s or float(os.environ.get("WI_CONTROL_PLANE_TIMEOUT_S", "60"))

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict | None = None,
        temperature: float | None = None,
    ) -> str:
        # temperature is accepted for interface consistency but has nowhere
        # to go, same as BridgeLLMClient - the paired desktop's own model
        # decides.
        # The control plane's AI_TEST_REQUEST payload carries only `prompt` —
        # no separate system field (see messageTypes.ts in wi-desktop-bridge)
        # — so the persona has to be folded in here, same as BridgeLLMClient.
        # There's no API-level JSON mode either (unlike OpenAIChatLLMClient) -
        # response_format has to become an explicit instruction folded into
        # that same blob instead of a structured param the desktop bridge's
        # model could enforce.
        system = _fold_response_format_into_system(system, response_format)
        prompt = f"{system}\n\n{user_prompt}"
        body = json.dumps({
            "prompt": prompt,
            "timeoutMs": int(self._timeout_s * 1000),
        }).encode("utf-8")
        pair_path = urllib.parse.quote(self._pair_id, safe="")
        request = urllib.request.Request(
            f"{self._base}/v1/pairs/{pair_path}/ask",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._token}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s + 5) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            # Auth/pairing failures (bad token, unknown/revoked pair) come
            # back as a non-2xx status with {ok:false, code, message} — see
            # errorBody() in wi-control-plane's routes.js.
            try:
                result = json.loads(error.read().decode("utf-8"))
                message = result.get("message") or f"Wi Control Plane error (HTTP {error.code})."
            except (json.JSONDecodeError, UnicodeDecodeError):
                message = f"Wi Control Plane error (HTTP {error.code})."
            raise RuntimeError(message) from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise RuntimeError(f"Could not reach the Wi Control Plane: {error}") from error

        # In-band failures (desktop offline, timeout, invalid prompt) come
        # back as HTTP 200 with success:false — see askViaHttp in service.js.
        if not result.get("success"):
            raise RuntimeError(result.get("message") or "Your Personal AI Computer could not answer that.")
        return str(result.get("text", ""))

    def complete_stream(
        self,
        system: str,
        user_prompt: str,
        on_delta: Callable[[str], None],
        max_tokens: int = 400,
    ) -> str:
        """Real streaming: POSTs to /ask/stream and reads the SSE response
        incrementally, calling `on_delta` for each `delta` event as it
        arrives over the wire — genuine token-by-token delivery, not a
        replay of an already-complete string (see routes.js's SSE endpoint
        and ollamaClient.ts's chatWithOllamaStream on the other end).
        """
        prompt = f"{system}\n\n{user_prompt}"
        body = json.dumps({
            "prompt": prompt,
            "timeoutMs": int(self._timeout_s * 1000),
        }).encode("utf-8")
        pair_path = urllib.parse.quote(self._pair_id, safe="")
        request = urllib.request.Request(
            f"{self._base}/v1/pairs/{pair_path}/ask/stream",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._token}",
                "Accept": "text/event-stream",
            },
            method="POST",
        )

        final_success: bool | None = None
        final_text = ""
        final_message: str | None = None
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s + 5) as response:
                for event, data in _iter_sse_events(response):
                    try:
                        payload = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if event == "delta":
                        delta = str(payload.get("delta", ""))
                        if delta:
                            on_delta(delta)
                    elif event == "done":
                        final_success = bool(payload.get("success"))
                        final_text = str(payload.get("text", ""))
                        final_message = payload.get("message")
        except urllib.error.HTTPError as error:
            try:
                result = json.loads(error.read().decode("utf-8"))
                message = result.get("message") or f"Wi Control Plane error (HTTP {error.code})."
            except (json.JSONDecodeError, UnicodeDecodeError):
                message = f"Wi Control Plane error (HTTP {error.code})."
            raise RuntimeError(message) from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise RuntimeError(f"Could not reach the Wi Control Plane: {error}") from error

        if final_success is None:
            raise RuntimeError("The Wi Control Plane closed the stream without a final response.")
        if not final_success:
            raise RuntimeError(final_message or "Your Personal AI Computer could not answer that.")
        return final_text


def _first_hosted_fallback() -> LLMClient:
    """The same priority get_default_client() itself uses when control
    plane isn't configured at all - ending in OfflineTemplateLLMClient is
    correct here, since that genuinely means no backend is configured for
    this whole process, not that one already-configured backend failed.
    """
    if os.environ.get("ANTHROPIC_API_KEY"):
        return AnthropicLLMClient()
    if os.environ.get("OPENAI_API_KEY"):
        return OpenAIChatLLMClient()
    return OfflineTemplateLLMClient()


def _real_hosted_fallback() -> LLMClient:
    """What ControlPlaneWithFallbackLLMClient falls back to once the
    control plane has actually failed - deliberately excludes
    OfflineTemplateLLMClient, unlike _first_hosted_fallback above.

    Verified against real ingestion: when this resolved to the offline
    template, its canned "Here's a quick look... no backend is configured"
    text got returned as if it were a real completion, and calls that
    treat any non-empty string as valid output (the ingestion cleaning
    step, Graphiti's own extraction) wrote that fabricated text into the
    graph as if it were the real email body - silent data corruption, not
    a visible failure. Raising instead is safe everywhere this is called:
    every caller already has a real handler for a failed call (a caught
    exception that keeps the original text, or a genuine ingestion
    failure that gets logged and can be retried) - none of them has a
    handler for "this text looks fine but is actually fabricated."
    """
    if os.environ.get("ANTHROPIC_API_KEY"):
        return AnthropicLLMClient()
    if os.environ.get("OPENAI_API_KEY"):
        return OpenAIChatLLMClient()
    raise RuntimeError(
        "Control plane failed and no real hosted fallback (ANTHROPIC_API_KEY or "
        "OPENAI_API_KEY) is configured - refusing to fall back to placeholder text."
    )


class ControlPlaneWithFallbackLLMClient(LLMClient):
    """ControlPlaneLLMClient as the primary model, with a real hosted
    client as a safety net.

    Ingestion runs unattended on a fixed cron schedule - a client that
    hard-fails whenever the one paired desktop happens to be asleep would
    silently stop growing the graph for every user on that cycle, not just
    degrade one answer. One short retry absorbs a transient blip (a
    control-plane timeout under load, a WebSocket hiccup) before actually
    falling back, so a real desktop outage still hits the fallback rather
    than retrying it forever.

    _semaphore caps how many requests this process sends to the paired
    desktop at once, independent of how many callers ask concurrently
    (Graphiti's own extraction issues several LLM calls per episode, and
    several episodes/users can be syncing at once) - one desktop running a
    local model has nowhere near a hosted API's concurrency headroom.
    Sized via WI_CONTROL_PLANE_MAX_CONCURRENT, shared by every instance in
    this process since it's throttling one shared remote resource, not
    per-instance state.
    """

    _semaphore = threading.Semaphore(int(os.environ.get("WI_CONTROL_PLANE_MAX_CONCURRENT", "2")))

    def __init__(self):
        self._primary = ControlPlaneLLMClient()

    def complete(
        self,
        system: str,
        user_prompt: str,
        max_tokens: int = 400,
        response_format: dict | None = None,
        temperature: float | None = None,
    ) -> str:
        with self._semaphore:
            for attempt in range(2):
                try:
                    return self._primary.complete(
                        system, user_prompt, max_tokens, response_format=response_format, temperature=temperature
                    )
                except Exception:
                    if attempt == 0:
                        time.sleep(1)

        # Only resolved once the control plane has actually failed twice -
        # never at __init__ time, so this raising when nothing real is
        # configured doesn't break the (common) case where the control
        # plane just works and no fallback is ever needed.
        fallback = _real_hosted_fallback()
        fallback_kwargs: dict = {}
        if temperature is not None:
            fallback_kwargs["temperature"] = temperature
        if response_format is not None and isinstance(fallback, OpenAIChatLLMClient):
            fallback_kwargs["response_format"] = response_format
        return fallback.complete(system, user_prompt, max_tokens, **fallback_kwargs)


def get_default_client() -> LLMClient:
    if os.environ.get("WI_BRIDGE_URL"):
        return BridgeLLMClient()
    if os.environ.get("WI_CONTROL_PLANE_PAIR_ID") and os.environ.get("WI_CONTROL_PLANE_MOBILE_TOKEN"):
        return ControlPlaneWithFallbackLLMClient()
    return _first_hosted_fallback()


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
