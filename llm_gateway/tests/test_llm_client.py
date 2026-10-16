"""Ported from applications/wi_agent/tests/test_llm_client.py, minus the
cases that depended on that app's briefs/system_prompt modules (not part of
this port - see clients/llm_client.py's module docstring).
"""
import threading
import time
from unittest.mock import patch

from llm_gateway.clients import llm_client


def test_offline_client_returns_nonempty_reply():
    client = llm_client.OfflineTemplateLLMClient()
    reply = client.complete("You are Wi.", "Summarize my recent activity.")
    assert reply.strip()


def test_build_client_is_offline_for_unknown_provider():
    client = llm_client.build_client("offline")
    assert isinstance(client, llm_client.OfflineTemplateLLMClient)


def test_build_client_returns_openai_client_for_openai_provider():
    client = llm_client.build_client("openai", model="gpt-4o-mini", api_key="sk-test")
    assert isinstance(client, llm_client.OpenAIChatLLMClient)


def test_build_client_returns_anthropic_client_for_anthropic_provider():
    client = llm_client.build_client(
        "anthropic", model="claude-haiku-4-5-20251001", api_key="sk-ant-test"
    )
    assert isinstance(client, llm_client.AnthropicLLMClient)


def test_openai_client_forwards_response_format():
    client = llm_client.OpenAIChatLLMClient(model="gpt-4o-mini", api_key="sk-test")

    fake_response = type(
        "FakeResponse",
        (),
        {"choices": [type("Choice", (), {"message": type("Msg", (), {"content": '{"ok": true}'})()})()]},
    )()
    with patch.object(
        client._client.chat.completions, "create", return_value=fake_response
    ) as mock_create:
        result = client.complete(
            "You are a JSON API.", "Return ok:true", response_format={"type": "json_object"}
        )
    assert result == '{"ok": true}'
    assert mock_create.call_args.kwargs["response_format"] == {"type": "json_object"}


def test_openai_client_accepts_a_byok_api_key_and_custom_base_url():
    client = llm_client.OpenAIChatLLMClient(
        model="Qwen2.5-32B-Instruct",
        api_key="vast-instance-key",
        base_url="http://203.0.113.10:8000/v1",
    )
    assert client._model == "Qwen2.5-32B-Instruct"
    assert str(client._client.base_url) == "http://203.0.113.10:8000/v1/"
    assert client._client.api_key == "vast-instance-key"


def test_anthropic_client_accepts_a_byok_api_key_and_model():
    client = llm_client.AnthropicLLMClient(model="claude-haiku-4-5-20251001", api_key="sk-ant-byok")
    assert client._model == "claude-haiku-4-5-20251001"
    assert client._client.api_key == "sk-ant-byok"


def test_anthropic_client_folds_response_format_into_system():
    client = llm_client.AnthropicLLMClient(model="claude-haiku-4-5-20251001", api_key="sk-ant-test")
    fake_response = type(
        "FakeResponse",
        (),
        {"content": [type("Block", (), {"type": "text", "text": '{"ok": true}'})()]},
    )()
    with patch.object(client._client.messages, "create", return_value=fake_response) as mock_create:
        client.complete("You are Wi.", "Return ok:true", response_format={"type": "json_object"})
    sent_system = mock_create.call_args.kwargs["system"]
    assert "Respond with valid JSON only" in sent_system


def test_openai_client_max_concurrent_bounds_in_flight_requests(monkeypatch):
    """OPENAI_MAX_CONCURRENT protects a capacity-constrained self-hosted
    backend (e.g. one vast.ai GPU) by gating complete() on a module-level
    semaphore. Patches that semaphore directly (monkeypatch reverts it
    automatically) rather than reloading the module with the env var set -
    reloading llm_client would rebind its classes to new objects that other
    already-imported modules (main.py, clients/__init__.py) don't see,
    breaking isinstance checks in other test files that run afterward.
    """
    monkeypatch.setattr(llm_client, "_openai_concurrency_semaphore", threading.Semaphore(2))
    client = llm_client.OpenAIChatLLMClient(model="gpt-4o-mini", api_key="vast-key")

    current = 0
    peak = 0
    lock = threading.Lock()

    def fake_create(*_args, **_kwargs):
        nonlocal current, peak
        with lock:
            current += 1
            peak = max(peak, current)
        time.sleep(0.05)
        with lock:
            current -= 1
        return type(
            "R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": "ok"})()})()]}
        )()

    with patch.object(client._client.chat.completions, "create", side_effect=fake_create):
        threads = [threading.Thread(target=client.complete, args=("sys", "hi")) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    assert peak == 2


_WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the weather for a city.",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
    },
}


def test_default_complete_with_tools_ignores_tools_and_just_answers():
    """OfflineTemplateLLMClient (and any client that doesn't override this)
    gets a working, if tool-blind, fallback for free - same fallback
    pattern complete_stream() already relies on.
    """
    client = llm_client.OfflineTemplateLLMClient()
    result = client.complete_with_tools("sys", "What's the weather?", [_WEATHER_TOOL])
    assert result.text.strip()
    assert result.tool_calls == []


def test_openai_client_complete_with_tools_parses_tool_call_arguments():
    client = llm_client.OpenAIChatLLMClient(model="gpt-4o-mini", api_key="sk-test")

    fake_tool_call = type(
        "ToolCall",
        (),
        {
            "id": "call_123",
            "function": type("Fn", (), {"name": "get_weather", "arguments": '{"city": "Austin"}'})(),
        },
    )()
    fake_message = type("Msg", (), {"content": None, "tool_calls": [fake_tool_call]})()
    fake_response = type("Response", (), {"choices": [type("Choice", (), {"message": fake_message})()]})()

    with patch.object(client._client.chat.completions, "create", return_value=fake_response) as mock_create:
        result = client.complete_with_tools("sys", "weather in Austin?", [_WEATHER_TOOL])

    assert result.text == ""
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0] == llm_client.ToolCall(id="call_123", name="get_weather", arguments={"city": "Austin"})
    assert mock_create.call_args.kwargs["tools"] == [_WEATHER_TOOL]


def test_openai_client_complete_with_tools_handles_no_tool_call():
    client = llm_client.OpenAIChatLLMClient(model="gpt-4o-mini", api_key="sk-test")
    fake_message = type("Msg", (), {"content": "No tool needed.", "tool_calls": None})()
    fake_response = type("Response", (), {"choices": [type("Choice", (), {"message": fake_message})()]})()

    with patch.object(client._client.chat.completions, "create", return_value=fake_response):
        result = client.complete_with_tools("sys", "hi", [_WEATHER_TOOL])

    assert result.text == "No tool needed."
    assert result.tool_calls == []


def test_anthropic_client_complete_with_tools_converts_schema_and_parses_tool_use():
    client = llm_client.AnthropicLLMClient(model="claude-haiku-4-5-20251001", api_key="sk-ant-test")

    text_block = type("Block", (), {"type": "text", "text": "Let me check."})()
    tool_block = type(
        "Block", (), {"type": "tool_use", "id": "toolu_1", "name": "get_weather", "input": {"city": "Austin"}}
    )()
    fake_response = type("Response", (), {"content": [text_block, tool_block]})()

    with patch.object(client._client.messages, "create", return_value=fake_response) as mock_create:
        result = client.complete_with_tools("sys", "weather in Austin?", [_WEATHER_TOOL])

    assert result.text == "Let me check."
    assert result.tool_calls == [llm_client.ToolCall(id="toolu_1", name="get_weather", arguments={"city": "Austin"})]
    sent_tools = mock_create.call_args.kwargs["tools"]
    assert sent_tools == [
        {"name": "get_weather", "description": "Get the weather for a city.", "input_schema": _WEATHER_TOOL["function"]["parameters"]}
    ]
