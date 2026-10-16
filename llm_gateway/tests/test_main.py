"""Covers main.py's request-level behavior not already exercised via
clients/llm_client.py's own tests - specifically _resolve_client's BYOK
per-request override (ChatCompletionRequest.api_key/provider/base_url)
and /v1/chat/completions' tools-request shaping into an OpenAI-style
tool_calls response.
"""
from unittest.mock import patch

from fastapi.testclient import TestClient

from llm_gateway.clients import AnthropicLLMClient, OfflineTemplateLLMClient, OpenAIChatLLMClient
from llm_gateway.clients.llm_client import ToolCall, ToolCompletionResult
from llm_gateway.main import ChatCompletionRequest, _resolve_client, app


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


def test_resolve_client_defaults_to_openai_when_base_url_given():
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


_TOOL = {
    "type": "function",
    "function": {"name": "get_weather", "description": "Get weather", "parameters": {"type": "object"}},
}


def test_chat_completions_with_tools_returns_openai_shaped_tool_calls(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    client = TestClient(app)
    fake_result = ToolCompletionResult(text="", tool_calls=[ToolCall(id="call_1", name="get_weather", arguments={"city": "Austin"})])

    with patch.object(OfflineTemplateLLMClient, "complete_with_tools", return_value=fake_result):
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "weather?"}], "tools": [_TOOL]},
        )

    assert response.status_code == 200
    message = response.json()["choices"][0]["message"]
    assert message["tool_calls"] == [
        {"id": "call_1", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Austin"}'}}
    ]
    assert response.json()["choices"][0]["finish_reason"] == "tool_calls"


def test_chat_completions_with_tools_and_no_tool_call_returns_plain_text(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    client = TestClient(app)
    fake_result = ToolCompletionResult(text="No tool needed.", tool_calls=[])

    with patch.object(OfflineTemplateLLMClient, "complete_with_tools", return_value=fake_result):
        response = client.post(
            "/v1/chat/completions",
            json={"messages": [{"role": "user", "content": "hi"}], "tools": [_TOOL]},
        )

    body = response.json()
    assert body["choices"][0]["message"]["content"] == "No tool needed."
    assert "tool_calls" not in body["choices"][0]["message"]
    assert body["choices"][0]["finish_reason"] == "stop"


def test_chat_completions_rejects_stream_and_tools_together():
    client = TestClient(app)
    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}], "tools": [_TOOL], "stream": True},
    )
    assert response.status_code == 400


def test_chat_completions_without_tools_is_unchanged(monkeypatch):
    """The existing, pre-tools behavior - omitting `tools` entirely must
    still work exactly as before this feature existed.
    """
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    client = TestClient(app)
    response = client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]})
    assert response.status_code == 200
    assert "tool_calls" not in response.json()["choices"][0]["message"]
