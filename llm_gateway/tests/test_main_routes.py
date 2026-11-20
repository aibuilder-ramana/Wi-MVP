"""The gateway's HTTP routes end to end (llm_gateway/main.py), with the
service token supplied. The LLM itself is a fake LLMClient - routing,
streaming, error mapping and response shapes are what's under test here;
provider HTTP behaviour is covered in test_provider_http.py.
"""
import json

import pytest
from fastapi.testclient import TestClient

from llm_gateway import main
from llm_gateway.clients.llm_client import LLMClient
from llm_gateway.config import LLMConfig, get_settings

TOKEN = "s3cret-test-token"
AUTH = {"X-Service-Token": TOKEN}


@pytest.fixture(autouse=True)
def service_token(monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)


@pytest.fixture(autouse=True)
def offline_settings(monkeypatch):
    """No provider keys, whatever the local environment holds."""
    settings = get_settings().model_copy(update={"llm": LLMConfig(
        LLM_PROVIDER="offline", LLM_MODEL="", LLM_BASE_URL="", OPENAI_API_KEY="", ANTHROPIC_API_KEY="",
        OPENAI_EMBEDDING_MODEL="text-embedding-3-small",
    )})
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    return settings


@pytest.fixture
def client():
    with TestClient(main.app, raise_server_exceptions=False) as test_client:  # runs the lifespan
        yield test_client


class FakeLLM(LLMClient):
    def __init__(self, reply="Hello from the fake", deltas=None, error=None):
        self.reply, self.deltas, self.error = reply, deltas, error
        self.calls = []

    def complete(self, system, user_prompt, max_tokens=400, response_format=None, temperature=None):
        self.calls.append({"system": system, "prompt": user_prompt, "max_tokens": max_tokens, "response_format": response_format})
        if self.error:
            raise self.error
        return self.reply

    def complete_stream(self, system, user_prompt, on_delta, max_tokens=400):
        if self.deltas is None:
            return super().complete_stream(system, user_prompt, on_delta, max_tokens)
        for delta in self.deltas:
            if isinstance(delta, Exception):
                raise delta
            on_delta(delta)
        return "".join(d for d in self.deltas if isinstance(d, str))


def _use(monkeypatch, fake):
    monkeypatch.setattr(main, "_resolve_client", lambda request: fake)
    return fake


def _chat(client, **body):
    body.setdefault("messages", [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}])
    return client.post("/v1/chat/completions", json=body, headers=AUTH)


def _sse_events(response):
    return [line[len("data: "):] for line in response.text.splitlines() if line.startswith("data: ")]


# ------------------------------------------------------------------ chat

def test_chat_completion_returns_the_openai_shape(client, monkeypatch):
    fake = _use(monkeypatch, FakeLLM("All good."))
    response = _chat(client, model="gpt-4o-mini", max_tokens=50)
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["id"].startswith("chatcmpl-")
    assert body["model"] == "gpt-4o-mini"
    assert body["choices"] == [{"index": 0, "message": {"role": "assistant", "content": "All good."}, "finish_reason": "stop"}]
    assert fake.calls == [{"system": "Be brief.", "prompt": "user: hi", "max_tokens": 50, "response_format": None}]


def test_chat_completion_with_the_default_offline_client(client):
    response = _chat(client)
    assert response.status_code == 200
    assert response.json()["model"] == "OfflineTemplateLLMClient"
    assert "No backend is configured" in response.json()["choices"][0]["message"]["content"]


def test_response_format_is_passed_through(client, monkeypatch):
    fake = _use(monkeypatch, FakeLLM("{}"))
    assert _chat(client, response_format={"type": "json_object"}).status_code == 200
    assert fake.calls[0]["response_format"] == {"type": "json_object"}


def test_empty_messages_are_a_400(client):
    response = _chat(client, messages=[])
    assert response.status_code == 400
    assert response.json() == {"detail": "messages must not be empty"}


@pytest.mark.parametrize("body", [
    {"messages": [{"role": "tool", "content": "x"}]},
    {"messages": [{"role": "user"}]},
    {"messages": "hi"},
    {},
])
def test_malformed_requests_are_a_422(client, body):
    assert client.post("/v1/chat/completions", json=body, headers=AUTH).status_code == 422


def test_an_unapproved_byok_base_url_is_a_400(client, monkeypatch):
    monkeypatch.setenv("LLM_ALLOWED_BASE_URLS", "")
    response = _chat(client, api_key="k", base_url="https://evil.example.com/v1")
    assert response.status_code == 400
    assert "LLM_ALLOWED_BASE_URLS" in response.json()["detail"]


def test_a_provider_failure_is_a_502_with_its_message(client, monkeypatch):
    _use(monkeypatch, FakeLLM(error=RuntimeError("upstream rate limited")))
    response = _chat(client)
    assert response.status_code == 502
    assert response.json() == {"detail": "upstream rate limited"}


# --------------------------------------------------------------- streaming

def test_streaming_sends_one_chunk_per_delta_then_done(client, monkeypatch):
    _use(monkeypatch, FakeLLM(deltas=["Hel", "lo", "!"]))
    response = _chat(client, stream=True, model="m-1")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _sse_events(response)
    assert events[-1] == "[DONE]"
    chunks = [json.loads(e) for e in events[:-1]]
    assert [c["choices"][0]["delta"]["content"] for c in chunks] == ["Hel", "lo", "!"]
    assert {c["id"] for c in chunks} == {chunks[0]["id"]}
    assert all(c["object"] == "chat.completion.chunk" and c["model"] == "m-1" for c in chunks)


def test_streaming_a_client_without_real_streaming_sends_the_whole_reply_once(client, monkeypatch):
    _use(monkeypatch, FakeLLM("whole reply"))
    events = _sse_events(_chat(client, stream=True))
    assert len(events) == 2
    assert json.loads(events[0])["choices"][0]["delta"]["content"] == "whole reply"
    assert json.loads(events[0])["model"] == "FakeLLM"


def test_a_mid_stream_failure_sends_an_error_event_and_stops(client, monkeypatch):
    _use(monkeypatch, FakeLLM(deltas=["partial", RuntimeError("connection reset")]))
    events = _sse_events(_chat(client, stream=True))
    assert json.loads(events[0])["choices"][0]["delta"]["content"] == "partial"
    assert json.loads(events[-1]) == {"error": {"message": "connection reset"}}
    assert "[DONE]" not in events


def test_a_stream_that_fails_immediately_sends_only_the_error(client, monkeypatch):
    _use(monkeypatch, FakeLLM(deltas=[TimeoutError("timed out")]))
    assert [json.loads(e) for e in _sse_events(_chat(client, stream=True))] == [{"error": {"message": "timed out"}}]


# --------------------------------------------------------------- embeddings

def test_embeddings_for_a_single_string_use_the_offline_fallback(client):
    response = client.post("/v1/embeddings", json={"input": "hello world"}, headers=AUTH)
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "list"
    assert body["model"] == "feature-hash-384"
    assert len(body["data"]) == 1
    assert body["data"][0]["object"] == "embedding" and body["data"][0]["index"] == 0
    assert len(body["data"][0]["embedding"]) == 384
    assert body["usage"] == {"prompt_tokens": 2, "total_tokens": 2}


def test_embeddings_for_a_list_keep_input_order(client):
    response = client.post("/v1/embeddings", json={"input": ["a b c", "d"]}, headers=AUTH)
    data = response.json()["data"]
    assert [item["index"] for item in data] == [0, 1]
    assert response.json()["usage"]["total_tokens"] == 4


def test_embeddings_pass_the_configured_key_and_requested_model(client, monkeypatch, offline_settings):
    seen = {}

    async def fake_get_embeddings(texts, api_key, model, *, usage):
        seen.update(texts=texts, api_key=api_key, model=model, feature=usage.feature)
        return [[0.1, 0.2]], model

    monkeypatch.setattr(main, "get_embeddings", fake_get_embeddings)
    response = client.post("/v1/embeddings", json={"input": "x", "model": "text-embedding-3-large"}, headers=AUTH)
    assert response.json()["model"] == "text-embedding-3-large"
    assert seen == {"texts": ["x"], "api_key": "", "model": "text-embedding-3-large", "feature": "gateway.api"}


def test_an_unexpected_error_is_a_generic_500(client, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(main, "get_embeddings", broken)
    response = client.post("/v1/embeddings", json={"input": "x"}, headers=AUTH)
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "secret internals" not in response.text


def test_models_lists_the_configured_client(client):
    response = client.get("/v1/models", headers=AUTH)
    assert response.json() == {"data": [{"id": "OfflineTemplateLLMClient", "object": "model"}]}


def test_health_reports_the_service(client):
    body = client.get("/health").json()
    assert body["status"] == "healthy" and body["service"] == "llm-gateway"
