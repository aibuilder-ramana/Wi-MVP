"""The real provider clients (AnthropicLLMClient, OpenAIChatLLMClient, OpenAI
embeddings) against fake provider APIs.

Each SDK client is rebuilt around an httpx.MockTransport, so the real SDK
builds the request and parses the response (or raises its own error type) -
only the network is fake. SDK retries are off so a 429/5xx surfaces at once.
Nothing here reaches OpenAI or Anthropic.
"""
import json
import uuid

import anthropic
import httpx
import openai
import pytest

from llm_gateway import budget
from llm_gateway.clients import embeddings, llm_client
from llm_gateway.usage import Feature, LLMUsage

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")
TEST_USAGE = LLMUsage(Feature.INTERNAL_SCRIPT, TEST_USER)


@pytest.fixture(autouse=True)
def usage(monkeypatch):
    """Budget calls recorded in memory instead of Postgres."""
    recorded = {"checks": 0, "usage": []}

    def check():
        recorded["checks"] += 1

    monkeypatch.setattr(budget, "ensure_within_budget", check)
    monkeypatch.setattr(budget, "record_usage", lambda model, i, o=0, *, usage: recorded["usage"].append((model, i, o)))
    return recorded


def _sdk_httpx(sdk_module):
    """The httpx flavour an SDK is built on: newer anthropic releases moved
    to the `httpx2` fork and refuse a plain httpx client."""
    base_client = sdk_module._base_client
    return getattr(base_client, "httpx2", None) or getattr(base_client, "httpx", None) or httpx


class FakeAPI:
    """`respond` returns an httpx.Response or an httpx exception; both are
    translated to the SDK's own httpx flavour (`mod`) on the way out."""

    def __init__(self, respond, mod=httpx):
        self.respond = respond
        self.mod = mod
        self.requests = []

    def handler(self, request):
        self.requests.append(request)
        result = self.respond(request)
        if isinstance(result, Exception):
            raise getattr(self.mod, type(result).__name__)(str(result))
        if self.mod is httpx:
            return result
        return self.mod.Response(result.status_code, content=result.content, headers=dict(result.headers))

    @property
    def last_json(self):
        return json.loads(self.requests[-1].content)


def _openai_client(respond, model="gpt-4o-mini", reasoning_effort=None):
    mod = _sdk_httpx(openai)
    api = FakeAPI(respond, mod)
    client = llm_client.OpenAIChatLLMClient(model=model, api_key="sk-test", usage=TEST_USAGE,
                                            reasoning_effort=reasoning_effort)
    client._client = openai.OpenAI(
        api_key="sk-test", max_retries=0, http_client=mod.Client(transport=mod.MockTransport(api.handler)),
    )
    return client, api


def _anthropic_client(respond, model="claude-haiku-4-5"):
    mod = _sdk_httpx(anthropic)
    api = FakeAPI(respond, mod)
    client = llm_client.AnthropicLLMClient(model=model, api_key="sk-ant-test", usage=TEST_USAGE)
    client._client = anthropic.Anthropic(
        api_key="sk-ant-test", max_retries=0, http_client=mod.Client(transport=mod.MockTransport(api.handler)),
    )
    return client, api


def _chat_completion(content="Hi there", model="gpt-4o-mini-2024-07-18", usage=True):
    body = {
        "id": "chatcmpl-1", "object": "chat.completion", "created": 1, "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
    }
    if usage:
        body["usage"] = {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
    return httpx.Response(200, json=body)


def _anthropic_message(blocks, usage=True):
    body = {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-4-5",
        "content": blocks, "stop_reason": "end_turn", "stop_sequence": None,
    }
    if usage:
        body["usage"] = {"input_tokens": 20, "output_tokens": 5}
    return httpx.Response(200, json=body)


def _error(status, message="nope", kind="error"):
    return lambda request: httpx.Response(status, json={"error": {"message": message, "type": kind}})


# ------------------------------------------------------------------ OpenAI

def test_openai_request_shape_and_usage(usage):
    client, api = _openai_client(lambda request: _chat_completion("Hello!"))
    assert client.complete("sys", "user prompt", 77, {"type": "json_object"}, temperature=0.1) == "Hello!"
    request = api.requests[0]
    assert request.url.path.endswith("/chat/completions")
    assert request.headers["Authorization"] == "Bearer sk-test"
    body = api.last_json
    assert body["model"] == "gpt-4o-mini"
    assert body["max_tokens"] == 77
    assert body["store"] is False  # zero data retention
    assert body["temperature"] == 0.1
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "user prompt"}]
    assert usage["checks"] == 1
    assert usage["usage"] == [("gpt-4o-mini-2024-07-18", 12, 3)]  # priced by the model that answered
    assert "reasoning_effort" not in body and "max_completion_tokens" not in body   # unchanged without it


def test_openai_reasoning_models_get_their_own_limit_and_effort(usage):
    client, api = _openai_client(lambda request: _chat_completion("Hi"), model="gpt-6-luna", reasoning_effort="none")
    assert client.complete("sys", "prompt", 300) == "Hi"
    body = api.last_json
    # Reasoning models refuse max_tokens; "none" answers with no reasoning tokens.
    assert body["max_completion_tokens"] == 300 and "max_tokens" not in body
    assert body["reasoning_effort"] == "none" and body["store"] is False


def test_build_client_passes_reasoning_effort_to_openai_only():
    from llm_gateway.clients import build_client

    openai_client = build_client("openai", "gpt-6-luna", "sk-test", usage=TEST_USAGE, reasoning_effort="none")
    assert openai_client._limits(100) == {"max_completion_tokens": 100, "reasoning_effort": "none"}
    assert build_client("openai", "gpt-4o-mini", "sk-test", usage=TEST_USAGE)._limits(100) == {"max_tokens": 100}
    assert isinstance(build_client("anthropic", "claude", "sk-ant", usage=TEST_USAGE, reasoning_effort="none"),
                      llm_client.AnthropicLLMClient)


def test_openai_without_usage_or_content_returns_empty_text(usage):
    client, api = _openai_client(lambda request: _chat_completion(content=None, usage=False))
    assert client.complete("s", "p") == ""
    assert "temperature" not in api.last_json and "response_format" not in api.last_json
    assert usage["usage"] == []


@pytest.mark.parametrize("status,error_type", [
    (401, openai.AuthenticationError),
    (429, openai.RateLimitError),
    (400, openai.BadRequestError),
    (500, openai.InternalServerError),
])
def test_openai_http_errors_raise_the_sdk_error(status, error_type, usage):
    client, _ = _openai_client(_error(status))
    with pytest.raises(error_type):
        client.complete("s", "p")
    assert usage["usage"] == []


def test_openai_timeout_raises(usage):
    client, _ = _openai_client(lambda request: httpx.ReadTimeout("slow"))
    with pytest.raises(openai.APITimeoutError):
        client.complete("s", "p")


def test_openai_malformed_response_raises():
    client, _ = _openai_client(lambda request: httpx.Response(200, json={"id": "x", "choices": []}))
    with pytest.raises(IndexError):
        client.complete("s", "p")


def test_openai_budget_refusal_happens_before_any_request(monkeypatch):
    def refuse():
        raise budget.LLMBudgetExceeded("cap reached")

    monkeypatch.setattr(budget, "ensure_within_budget", refuse)
    client, api = _openai_client(lambda request: _chat_completion())
    with pytest.raises(budget.LLMBudgetExceeded):
        client.complete("s", "p")
    assert api.requests == []


def test_openai_default_stream_emits_the_whole_reply_once():
    client, _ = _openai_client(lambda request: _chat_completion("full text"))
    deltas = []
    assert client.complete_stream("s", "p", deltas.append) == "full text"
    assert deltas == ["full text"]


def test_an_empty_reply_emits_no_delta():
    client, _ = _openai_client(lambda request: _chat_completion(""))
    deltas = []
    assert client.complete_stream("s", "p", deltas.append) == ""
    assert deltas == []


# --------------------------------------------------------------- Anthropic

def test_anthropic_request_shape_joins_text_blocks_and_records_usage(usage):
    client, api = _anthropic_client(lambda request: _anthropic_message([
        {"type": "text", "text": "Part one. "},
        {"type": "tool_use", "id": "t1", "name": "x", "input": {}},
        {"type": "text", "text": "Part two."},
    ]))
    assert client.complete("sys", "question", 64) == "Part one. Part two."
    request = api.requests[0]
    assert request.url.path == "/v1/messages"
    # The key header differs across anthropic SDK versions (x-api-key vs a
    # bearer Authorization); either way it must carry our key.
    sent = request.headers.get("x-api-key") or request.headers.get("authorization", "").removeprefix("Bearer ")
    assert sent == "sk-ant-test"
    body = api.last_json
    assert body == {
        "model": "claude-haiku-4-5",
        "max_tokens": 64,
        "system": "sys",
        "messages": [{"role": "user", "content": "question"}],
    }
    assert usage["usage"] == [("claude-haiku-4-5", 20, 5)]


def test_anthropic_json_mode_is_folded_into_the_system_prompt():
    client, api = _anthropic_client(lambda request: _anthropic_message([{"type": "text", "text": "{}"}]))
    client.complete("", "q", response_format={"type": "json_schema"})
    assert api.last_json["system"].startswith("Respond with valid JSON only")
    assert "temperature" not in api.last_json


@pytest.mark.parametrize("status,error_type", [
    (401, anthropic.AuthenticationError),
    (429, anthropic.RateLimitError),
    (500, anthropic.InternalServerError),
    (529, anthropic.APIStatusError),  # overloaded
])
def test_anthropic_http_errors_raise_the_sdk_error(status, error_type, usage):
    client, _ = _anthropic_client(_error(status))
    with pytest.raises(error_type) as excinfo:
        client.complete("s", "p")
    assert excinfo.value.status_code == status
    assert usage["usage"] == []


def test_anthropic_connection_failure_raises():
    client, _ = _anthropic_client(lambda request: httpx.ConnectError("refused"))
    with pytest.raises(anthropic.APIConnectionError):
        client.complete("s", "p")


# ------------------------------------------------------------- embeddings

@pytest.fixture
def embeddings_api(monkeypatch):
    holder = {}
    real_async_openai = openai.AsyncOpenAI

    def install(respond):
        mod = _sdk_httpx(openai)
        api = FakeAPI(respond, mod)
        holder["api"] = api
        monkeypatch.setattr(openai, "AsyncOpenAI", lambda api_key: real_async_openai(
            api_key=api_key, max_retries=0,
            http_client=mod.AsyncClient(transport=mod.MockTransport(api.handler)),
        ))
        return api

    return install


@pytest.mark.asyncio
async def test_openai_embeddings_are_returned_in_input_order(embeddings_api, usage):
    api = embeddings_api(lambda request: httpx.Response(200, json={
        "object": "list", "model": "text-embedding-3-small",
        "data": [
            {"object": "embedding", "index": 1, "embedding": [0.0, 1.0]},
            {"object": "embedding", "index": 0, "embedding": [1.0, 0.0]},
        ],
        "usage": {"prompt_tokens": 4, "total_tokens": 4},
    }))
    vectors, model = await embeddings.get_embeddings(["first", "second"], api_key="sk-test", usage=TEST_USAGE)
    assert vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert model == "text-embedding-3-small"
    assert api.last_json["input"] == ["first", "second"]
    assert usage["checks"] == 1
    assert usage["usage"] == [("text-embedding-3-small", 4, 0)]


@pytest.mark.asyncio
async def test_openai_embeddings_rate_limit_raises(embeddings_api, usage):
    embeddings_api(_error(429, "Rate limit reached"))
    with pytest.raises(openai.RateLimitError):
        await embeddings.get_embeddings(["x"], api_key="sk-test", model="text-embedding-3-large", usage=TEST_USAGE)
    assert usage["usage"] == []


@pytest.mark.asyncio
async def test_openai_embeddings_bad_key_raises(embeddings_api):
    embeddings_api(_error(401, "Incorrect API key provided"))
    with pytest.raises(openai.AuthenticationError):
        await embeddings.get_embeddings(["x"], api_key="sk-wrong", usage=TEST_USAGE)


@pytest.mark.asyncio
async def test_no_texts_means_no_request(embeddings_api):
    api = embeddings_api(lambda request: pytest.fail("must not call OpenAI"))
    assert await embeddings.get_embeddings([], api_key="sk-test", usage=TEST_USAGE) == ([], "none")
    assert api.requests == []


@pytest.mark.asyncio
async def test_without_a_key_the_feature_hash_fallback_is_used():
    vectors, model = await embeddings.get_embeddings(["Hello, hello world", "!!!"], usage=TEST_USAGE)
    assert model == "feature-hash-384"
    assert len(vectors[0]) == embeddings.DEFAULT_DIM
    assert sum(v * v for v in vectors[0]) == pytest.approx(1.0)  # unit length
    assert vectors[1] == [0.0] * embeddings.DEFAULT_DIM          # no tokens


def test_feature_hash_is_deterministic_and_case_insensitive():
    assert embeddings.feature_hash_embedding("Wi Rocks", dim=16) == embeddings.feature_hash_embedding("wi rocks", dim=16)
    assert embeddings.feature_hash_embedding("alpha", dim=16) != embeddings.feature_hash_embedding("beta gamma", dim=16)
