"""Pluggable LLM call surface behind the "Wi" persona.

The dc.html mockup calls `window.claude.complete()` and describes itself as a
"Demo mockup". This module keeps that spirit: `OfflineTemplateLLMClient` is
the default so the app is fully demoable with no API key, and
`AnthropicLLMClient` is a documented drop-in for a real model once a key is
configured (env var `ANTHROPIC_API_KEY`, model overridable via
`WI_AGENT_MODEL`, default `claude-opus-5`).

`BridgeLLMClient` is a third option: every install of the app shares one
hosted LLM reached through Wi-Bridge's relay (see CRITERIA.md §4a). No
per-user auth — set `WI_BRIDGE_URL` to the relay's `/v1/ask` endpoint.

`ControlPlaneLLMClient` is the real, production path: every install of the
app is hardwired (see ai/PythonBridge.kt's BuildConfig defaults) to one
shared pair on the already-deployed Wi Control Plane
(https://connect.getwi.app, source: the wi-control-plane repo nested in
Wi-Assistant), which relays to whichever wi-desktop-bridge is currently
paired. This is the default for the actual Android app; `BridgeLLMClient`
remains available for local-only testing against a plain wi-relay instance.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator


class LLMClient(ABC):
    @abstractmethod
    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        """Return the assistant's reply text for a single-turn request."""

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

    _TEMPLATES = {
        "day ahead": (
            "Here's what's ahead today.\n"
            "• 10:00am — Sync with Priya on the roadmap doc\n"
            "• 1:30pm — Lunch hold, no location set yet\n"
            "• 4:00pm — Call with the vendor about the renewal\n"
            "• Weather: warm and clear, good day to walk to the 4pm call\n"
            "• One bill is due tomorrow — the internet payment"
        ),
        "yesterday's recap": (
            "Yesterday wrapped up with most of your plan done.\n"
            "• The roadmap sync ran long but landed on a decision\n"
            "• You replied to 3 of 5 pending messages\n"
            "• The vendor call got rescheduled to today\n"
            "• No spending outside your usual pattern"
        ),
        "travel brief": (
            "Your upcoming trip is coming together.\n"
            "• Flights are booked, seat selection still open\n"
            "• Hotel confirmation is in your inbox, check-in matches your dates\n"
            "• Weather at the destination looks mild all week\n"
            "• One packing reminder: your adapter order hasn't shipped yet"
        ),
        "weekly meeting brief": (
            "Here's your week of meetings at a glance.\n"
            "• 3 recurring syncs, all confirmed\n"
            "• One new invite needs a response by end of day\n"
            "• Thursday looks the busiest — back-to-back from 10 to 2\n"
            "• Friday afternoon is still open"
        ),
        "monthly spending brief": (
            "Your spending this month is close to last month's.\n"
            "• Largest category: groceries and dining\n"
            "• One recurring subscription renewed automatically\n"
            "• You're slightly under budget for the month so far\n"
            "• No unusual or duplicate charges spotted"
        ),
        "pending payments brief": (
            "A couple of things need attention.\n"
            "• One bill is due in 3 days\n"
            "• A refund from an earlier return hasn't landed yet\n"
            "• Everything else on autopay is on track"
        ),
    }

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        key = user_prompt.strip().lower()
        for label, body in self._TEMPLATES.items():
            if label in key:
                return body
        return (
            "Here's a quick look based on what you asked.\n"
            "• I put together a plausible summary for this request\n"
            "• Connect a real model (set ANTHROPIC_API_KEY) for live answers\n"
            "• Everything here stays on your device either way"
        )


class AnthropicLLMClient(LLMClient):
    """Calls the real Anthropic Messages API. See skills/claude-api for SDK details."""

    def __init__(self, model: str | None = None):
        import anthropic

        self._client = anthropic.Anthropic()
        self._model = model or os.environ.get("WI_AGENT_MODEL", "claude-opus-5")

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        response = self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return "".join(block.text for block in response.content if block.type == "text")


class BridgeLLMClient(LLMClient):
    """Calls the one shared hosted LLM through a Wi-Bridge relay's `/v1/ask`.

    No per-user auth: every install of the app hits the same relay, which
    forwards to the one paired desktop bridge. See
    ../../../services/wi-relay/README.md in the Wi-Bridge repo for the wire
    protocol and CRITERIA.md §4a for why this is allowed to leave the device.
    """

    def __init__(self, bridge_url: str | None = None, timeout_s: float | None = None):
        base_url = (bridge_url or os.environ.get("WI_BRIDGE_URL", "")).strip().rstrip("/")
        if not base_url:
            raise ValueError("WI_BRIDGE_URL is not set.")
        self._ask_url = base_url if base_url.endswith("/v1/ask") else f"{base_url}/v1/ask"
        self._timeout_s = timeout_s or float(os.environ.get("WI_BRIDGE_TIMEOUT_S", "60"))

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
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

    No per-user pairing: every install of the app is hardwired to the same
    one pair (see CRITERIA.md §4a) — same tradeoff Wi-WebApp3 already made
    for its own visitors.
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

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        # The control plane's AI_TEST_REQUEST payload carries only `prompt` —
        # no separate system field (see messageTypes.ts in wi-desktop-bridge)
        # — so the persona has to be folded in here, same as BridgeLLMClient.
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


class AnthropicBYOKLLMClient(LLMClient):
    """Anthropic Messages API client used only for a user's verified BYOK key.

    Uses urllib rather than the Anthropic SDK because this module is embedded
    in Android with Chaquopy, where the SDK's native dependencies have no
    compatible wheel. The key is held only on this instance for the request.
    """

    def __init__(self, api_key: str, model: str | None = None, timeout_s: float = 60):
        api_key = _normalize_byok_key(api_key)
        if not api_key:
            raise ValueError("Anthropic API key is empty.")
        self._api_key = api_key
        self._model = model or os.environ.get("WI_ANTHROPIC_BYOK_MODEL", "claude-sonnet-4-5")
        self._timeout_s = timeout_s

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        body = json.dumps({
            "model": self._model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user_prompt}],
        }).encode("utf-8")
        request = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-Api-Key": self._api_key,
                "Anthropic-Version": "2023-06-01",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Anthropic rejected the request (HTTP {error.code}).") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise RuntimeError(f"Could not reach Anthropic: {error}") from error
        return "".join(
            str(block.get("text", ""))
            for block in result.get("content", [])
            if block.get("type") == "text"
        )


class OpenAIBYOKLLMClient(LLMClient):
    """OpenAI Chat Completions client used only for a verified BYOK key."""

    def __init__(self, api_key: str, model: str | None = None, timeout_s: float = 60):
        api_key = _normalize_byok_key(api_key)
        if not api_key:
            raise ValueError("OpenAI API key is empty.")
        self._api_key = api_key
        self._model = model or os.environ.get("WI_OPENAI_BYOK_MODEL", "gpt-4.1-mini")
        self._timeout_s = timeout_s

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        body = json.dumps({
            "model": self._model,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt},
            ],
        }).encode("utf-8")
        request = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout_s) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"OpenAI rejected the request (HTTP {error.code}).") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise RuntimeError(f"Could not reach OpenAI: {error}") from error
        choices = result.get("choices", [])
        if not choices:
            return ""
        return str(choices[0].get("message", {}).get("content", ""))


def _normalize_byok_key(api_key: str) -> str:
    """Remove common rich-text copy artifacts without changing key content."""
    return (
        api_key.strip()
        .replace("\\_", "_")
        .replace("\u200b", "")
        .replace("\u200c", "")
        .replace("\u200d", "")
        .replace("\ufeff", "")
    )


def get_byok_client(provider: str, api_key: str) -> LLMClient:
    normalized = provider.strip().upper()
    if normalized == "ANTHROPIC":
        return AnthropicBYOKLLMClient(api_key)
    if normalized == "OPENAI":
        return OpenAIBYOKLLMClient(api_key)
    raise ValueError(f"Unsupported cloud LLM provider: {provider}")


def verify_byok(provider: str, api_key: str) -> bool:
    """Validate a BYOK credential with the smallest useful inference call."""
    reply = get_byok_client(provider, api_key).complete(
        "You are verifying an API credential.",
        "Reply with OK.",
        max_tokens=8,
    )
    return bool(reply.strip())


class LLMGatewayClient(LLMClient):
    """Routes verified BYOK traffic to cloud, falling back to Wi's client.

    Cloud completion is deliberately assembled before invoking on_delta. If
    the cloud request fails, no partial cloud answer has reached the UI and
    the existing Wi streaming client can safely take over without mixing two
    providers' responses in one message bubble.
    """

    def __init__(
        self,
        fallback: LLMClient,
        cloud_provider: str = "",
        api_key: str = "",
        verified: bool = False,
    ):
        self._fallback = fallback
        self._cloud = None
        if api_key.strip() and verified:
            try:
                self._cloud = get_byok_client(cloud_provider, api_key)
            except (TypeError, ValueError):
                # Corrupt or future settings must not strand inference: the
                # established Wi route is always the safe operational path.
                self._cloud = None

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        if self._cloud is not None:
            try:
                reply = self._cloud.complete(system, user_prompt, max_tokens)
                if reply.strip():
                    return reply
            except Exception:
                pass
        return self._fallback.complete(system, user_prompt, max_tokens)

    def complete_stream(
        self,
        system: str,
        user_prompt: str,
        on_delta: Callable[[str], None],
        max_tokens: int = 400,
    ) -> str:
        if self._cloud is not None:
            try:
                reply = self._cloud.complete(system, user_prompt, max_tokens)
                if reply.strip():
                    on_delta(reply)
                    return reply
            except Exception:
                pass
        return self._fallback.complete_stream(system, user_prompt, on_delta, max_tokens)


def get_default_client() -> LLMClient:
    if os.environ.get("WI_BRIDGE_URL"):
        return BridgeLLMClient()
    if os.environ.get("WI_CONTROL_PLANE_PAIR_ID") and os.environ.get("WI_CONTROL_PLANE_MOBILE_TOKEN"):
        return ControlPlaneLLMClient()
    if os.environ.get("ANTHROPIC_API_KEY"):
        return AnthropicLLMClient()
    return OfflineTemplateLLMClient()
