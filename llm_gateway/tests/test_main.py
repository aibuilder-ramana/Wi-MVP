"""Covers main.py's request-level behavior not already exercised via
clients/llm_client.py's own tests - specifically _resolve_client's BYOK
per-request override (ChatCompletionRequest.api_key/provider/base_url).
"""
from llm_gateway.clients import AnthropicLLMClient, OpenAIChatLLMClient
from llm_gateway.main import ChatCompletionRequest, _resolve_client


def _request(**overrides) -> ChatCompletionRequest:
    return ChatCompletionRequest(messages=[{"role": "user", "content": "hi"}], **overrides)


def test_resolve_client_uses_default_client_without_an_api_key(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    client = _resolve_client(_request())
    from llm_gateway.clients import OfflineTemplateLLMClient

    assert isinstance(client, OfflineTemplateLLMClient)


def test_resolve_client_defaults_to_anthropic_when_api_key_given_with_no_base_url():
    client = _resolve_client(_request(api_key="sk-ant-byok", model="claude-haiku-4-5-20251001"))
    assert isinstance(client, AnthropicLLMClient)
    assert client._model == "claude-haiku-4-5-20251001"
    assert client._client.api_key == "sk-ant-byok"


def test_resolve_client_defaults_to_openai_when_base_url_given(monkeypatch):
    monkeypatch.setenv("LLM_ALLOWED_BASE_URLS", "http://203.0.113.10:8000/v1")
    client = _resolve_client(_request(
        api_key="vast-instance-key",
        base_url="http://203.0.113.10:8000/v1",
        model="Qwen2.5-32B-Instruct",
    ))
    assert isinstance(client, OpenAIChatLLMClient)
    assert client._model == "Qwen2.5-32B-Instruct"
    assert str(client._client.base_url) == "http://203.0.113.10:8000/v1/"


def test_resolve_client_respects_explicit_provider_override():
    client = _resolve_client(_request(api_key="sk-ant-byok", provider="anthropic"))
    assert isinstance(client, AnthropicLLMClient)


def test_an_unapproved_base_url_is_refused_so_user_data_never_leaves_approved_endpoints(monkeypatch):
    import pytest

    from llm_gateway.clients.llm_client import DisallowedLLMEndpoint

    monkeypatch.setenv("LLM_ALLOWED_BASE_URLS", "")
    with pytest.raises(DisallowedLLMEndpoint):
        _resolve_client(_request(api_key="k", base_url="https://evil.example.com/v1"))


def test_openai_requests_are_never_stored(monkeypatch):
    from llm_gateway.clients.llm_client import OpenAIChatLLMClient as Client

    client = Client(model="gpt-4o-mini", api_key="k", usage=LLMUsage(Feature.GATEWAY_API))
    sent = {}

    class _Completions:
        def create(self, **kwargs):
            sent.update(kwargs)
            from types import SimpleNamespace
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])

    from types import SimpleNamespace
    client._client = SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))
    client.complete("system", "prompt")
    assert sent["store"] is False


# --- auth: /v1/* needs the internal service token, /health doesn't ---------------

from fastapi.testclient import TestClient

from llm_gateway.main import app
from llm_gateway.usage import Feature, LLMUsage

_V1 = [("get", "/v1/models", None),
       ("post", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}]}),
       ("post", "/v1/embeddings", {"input": "hi"})]


def test_health_needs_no_token():
    assert TestClient(app).get("/health").status_code == 200


def test_v1_is_refused_when_no_token_is_configured(monkeypatch):
    monkeypatch.delenv("INTERNAL_SERVICE_TOKEN", raising=False)
    client = TestClient(app)
    for method, path, body in _V1:
        assert client.request(method, path, json=body, headers={"X-Service-Token": "anything"}).status_code == 401, path


def test_v1_is_refused_without_or_with_a_wrong_token(monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "s3cret")
    client = TestClient(app)
    for method, path, body in _V1:
        assert client.request(method, path, json=body).status_code == 401, path
        assert client.request(method, path, json=body, headers={"X-Service-Token": "wrong"}).status_code == 401, path


def test_v1_models_works_with_the_right_token(monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "s3cret")
    assert TestClient(app).get("/v1/models", headers={"X-Service-Token": "s3cret"}).status_code == 200
