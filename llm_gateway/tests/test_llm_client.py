"""Ported from applications/wi_agent/tests/test_llm_client.py, minus the
cases that depended on that app's briefs/system_prompt modules (not part of
this port - see clients/llm_client.py's module docstring).
"""
import io
import json
import urllib.error
from unittest.mock import patch

from llm_gateway.clients import llm_client


class _FakeUrlopenResponse(io.BytesIO):
    """Minimal stand-in for the context-manager object urlopen() returns."""

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


def test_offline_client_returns_nonempty_reply():
    client = llm_client.OfflineTemplateLLMClient()
    reply = client.complete("You are Wi.", "Summarize my recent activity.")
    assert reply.strip()


def test_get_default_client_is_offline_without_any_backend_configured(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("WI_BRIDGE_URL", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_PAIR_ID", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_MOBILE_TOKEN", raising=False)
    client = llm_client.get_default_client()
    assert isinstance(client, llm_client.OfflineTemplateLLMClient)


def test_get_default_client_uses_openai_when_only_openai_key_set(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("WI_BRIDGE_URL", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_PAIR_ID", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_MOBILE_TOKEN", raising=False)
    client = llm_client.get_default_client()
    assert isinstance(client, llm_client.OpenAIChatLLMClient)


def test_get_default_client_prefers_anthropic_over_openai(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("WI_BRIDGE_URL", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_PAIR_ID", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_MOBILE_TOKEN", raising=False)
    client = llm_client.get_default_client()
    assert isinstance(client, llm_client.AnthropicLLMClient)


def test_openai_client_forwards_response_format(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    client = llm_client.OpenAIChatLLMClient(model="gpt-4o-mini")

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


def _fake_response(body: dict):
    return _FakeUrlopenResponse(json.dumps(body).encode("utf-8"))


def test_bridge_client_returns_text_on_success():
    client = llm_client.BridgeLLMClient(bridge_url="http://localhost:3001")
    with patch("urllib.request.urlopen", return_value=_fake_response({"success": True, "text": "Hi there", "model": "qwen3:32b"})) as mock_urlopen:
        reply = client.complete("You are Wi.", "Say hi")
    assert reply == "Hi there"
    request = mock_urlopen.call_args.args[0]
    assert request.full_url == "http://localhost:3001/v1/ask"
    sent = json.loads(request.data.decode("utf-8"))
    assert sent == {"prompt": "Say hi", "system": "You are Wi.", "timeoutMs": 60_000}


def test_bridge_client_raises_on_relay_failure():
    client = llm_client.BridgeLLMClient(bridge_url="http://localhost:3001")
    with patch("urllib.request.urlopen", return_value=_fake_response({"success": False, "code": "BRIDGE_OFFLINE", "message": "offline"})):
        try:
            client.complete("You are Wi.", "Say hi")
            assert False, "expected RuntimeError"
        except RuntimeError as error:
            assert "offline" in str(error)


def test_bridge_client_requires_a_url(monkeypatch):
    monkeypatch.delenv("WI_BRIDGE_URL", raising=False)
    try:
        llm_client.BridgeLLMClient()
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_get_default_client_prefers_bridge_over_anthropic(monkeypatch):
    monkeypatch.setenv("WI_BRIDGE_URL", "http://localhost:3001")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.delenv("WI_CONTROL_PLANE_PAIR_ID", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_MOBILE_TOKEN", raising=False)
    client = llm_client.get_default_client()
    assert isinstance(client, llm_client.BridgeLLMClient)


def test_control_plane_client_returns_text_on_success():
    client = llm_client.ControlPlaneLLMClient(
        base_url="https://connect.getwi.app",
        pair_id="pair_4dcec725200f78e6",
        mobile_token="mws_test",
    )
    with patch(
        "urllib.request.urlopen",
        return_value=_fake_response({"success": True, "text": "Hi there", "model": "qwen3:32b"}),
    ) as mock_urlopen:
        reply = client.complete("You are Wi.", "Say hi")
    assert reply == "Hi there"
    request = mock_urlopen.call_args.args[0]
    assert request.full_url == "https://connect.getwi.app/v1/pairs/pair_4dcec725200f78e6/ask"
    assert request.get_header("Authorization") == "Bearer mws_test"
    sent = json.loads(request.data.decode("utf-8"))
    assert sent == {"prompt": "You are Wi.\n\nSay hi", "timeoutMs": 60_000}


def test_control_plane_client_folds_response_format_into_prompt():
    client = llm_client.ControlPlaneLLMClient(
        base_url="https://connect.getwi.app",
        pair_id="pair_4dcec725200f78e6",
        mobile_token="mws_test",
    )
    with patch(
        "urllib.request.urlopen",
        return_value=_fake_response({"success": True, "text": '{"ok": true}', "model": "qwen3:32b"}),
    ) as mock_urlopen:
        client.complete("You are Wi.", "Say hi", response_format={"type": "json_object"})
    sent = json.loads(mock_urlopen.call_args.args[0].data.decode("utf-8"))
    assert "Respond with valid JSON only" in sent["prompt"]


def test_control_plane_client_raises_on_in_band_failure():
    client = llm_client.ControlPlaneLLMClient(
        base_url="https://connect.getwi.app",
        pair_id="pair_4dcec725200f78e6",
        mobile_token="mws_test",
    )
    with patch(
        "urllib.request.urlopen",
        return_value=_fake_response({"success": False, "code": "DESKTOP_OFFLINE", "message": "Your Personal AI Computer is offline."}),
    ):
        try:
            client.complete("You are Wi.", "Say hi")
            assert False, "expected RuntimeError"
        except RuntimeError as error:
            assert "offline" in str(error)


def test_control_plane_client_raises_on_http_error():
    client = llm_client.ControlPlaneLLMClient(
        base_url="https://connect.getwi.app",
        pair_id="pair_4dcec725200f78e6",
        mobile_token="mws_bad",
    )
    error_body = _fake_response({"ok": False, "code": "UNAUTHORIZED", "message": "This request is not authorized for the selected pair."})
    http_error = urllib.error.HTTPError("https://connect.getwi.app/...", 401, "Unauthorized", None, error_body)
    with patch("urllib.request.urlopen", side_effect=http_error):
        try:
            client.complete("You are Wi.", "Say hi")
            assert False, "expected RuntimeError"
        except RuntimeError as error:
            assert "not authorized" in str(error)


def test_control_plane_client_requires_full_config(monkeypatch):
    monkeypatch.delenv("WI_CONTROL_PLANE_URL", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_PAIR_ID", raising=False)
    monkeypatch.delenv("WI_CONTROL_PLANE_MOBILE_TOKEN", raising=False)
    try:
        llm_client.ControlPlaneLLMClient()
        assert False, "expected ValueError"
    except ValueError:
        pass


def _sse_response(events: list[tuple[str, dict]]):
    lines = []
    for event, data in events:
        lines.append(f"event: {event}")
        lines.append(f"data: {json.dumps(data)}")
        lines.append("")
    return _FakeUrlopenResponse(("\n".join(lines) + "\n").encode("utf-8"))


def test_default_complete_stream_calls_on_delta_once_with_whole_reply():
    class _FixedClient(llm_client.LLMClient):
        def complete(self, system, user_prompt, max_tokens=400):
            return "a fixed reply"

    deltas = []
    result = _FixedClient().complete_stream("sys", "hi", deltas.append)
    assert deltas == ["a fixed reply"]
    assert result == "a fixed reply"


def test_control_plane_client_streams_deltas_and_returns_final_text():
    client = llm_client.ControlPlaneLLMClient(
        base_url="https://connect.getwi.app",
        pair_id="pair_4dcec725200f78e6",
        mobile_token="mws_test",
    )
    response = _sse_response([
        ("delta", {"delta": "Hello"}),
        ("delta", {"delta": " there"}),
        ("done", {"success": True, "text": "Hello there", "model": "qwen3:32b"}),
    ])
    deltas = []
    with patch("urllib.request.urlopen", return_value=response) as mock_urlopen:
        result = client.complete_stream("You are Wi.", "Say hi", deltas.append)
    assert deltas == ["Hello", " there"]
    assert result == "Hello there"
    request = mock_urlopen.call_args.args[0]
    assert request.full_url == "https://connect.getwi.app/v1/pairs/pair_4dcec725200f78e6/ask/stream"
    assert request.get_header("Accept") == "text/event-stream"
    sent = json.loads(request.data.decode("utf-8"))
    assert sent == {"prompt": "You are Wi.\n\nSay hi", "timeoutMs": 60_000}


def test_control_plane_client_stream_raises_on_in_band_failure():
    client = llm_client.ControlPlaneLLMClient(
        base_url="https://connect.getwi.app",
        pair_id="pair_4dcec725200f78e6",
        mobile_token="mws_test",
    )
    response = _sse_response([
        ("done", {"success": False, "code": "DESKTOP_OFFLINE", "message": "Your Personal AI Computer is offline."}),
    ])
    with patch("urllib.request.urlopen", return_value=response):
        try:
            client.complete_stream("You are Wi.", "Say hi", lambda d: None)
            assert False, "expected RuntimeError"
        except RuntimeError as error:
            assert "offline" in str(error)


def test_control_plane_client_stream_raises_on_http_error():
    client = llm_client.ControlPlaneLLMClient(
        base_url="https://connect.getwi.app",
        pair_id="pair_4dcec725200f78e6",
        mobile_token="mws_bad",
    )
    error_body = _fake_response({"ok": False, "code": "UNAUTHORIZED", "message": "This request is not authorized for the selected pair."})
    http_error = urllib.error.HTTPError("https://connect.getwi.app/...", 401, "Unauthorized", None, error_body)
    with patch("urllib.request.urlopen", side_effect=http_error):
        try:
            client.complete_stream("You are Wi.", "Say hi", lambda d: None)
            assert False, "expected RuntimeError"
        except RuntimeError as error:
            assert "not authorized" in str(error)


def test_control_plane_with_fallback_forwards_response_format_to_primary(monkeypatch):
    monkeypatch.setenv("WI_CONTROL_PLANE_URL", "https://connect.getwi.app")
    monkeypatch.setenv("WI_CONTROL_PLANE_PAIR_ID", "pair_4dcec725200f78e6")
    monkeypatch.setenv("WI_CONTROL_PLANE_MOBILE_TOKEN", "mws_test")
    client = llm_client.ControlPlaneWithFallbackLLMClient()
    with patch(
        "urllib.request.urlopen",
        return_value=_fake_response({"success": True, "text": '{"ok": true}', "model": "qwen3:32b"}),
    ) as mock_urlopen:
        client.complete("You are Wi.", "Say hi", response_format={"type": "json_object"})
    sent = json.loads(mock_urlopen.call_args.args[0].data.decode("utf-8"))
    assert "Respond with valid JSON only" in sent["prompt"]


def test_get_default_client_prefers_control_plane_over_anthropic(monkeypatch):
    monkeypatch.delenv("WI_BRIDGE_URL", raising=False)
    monkeypatch.setenv("WI_CONTROL_PLANE_URL", "https://connect.getwi.app")
    monkeypatch.setenv("WI_CONTROL_PLANE_PAIR_ID", "pair_4dcec725200f78e6")
    monkeypatch.setenv("WI_CONTROL_PLANE_MOBILE_TOKEN", "mws_test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    client = llm_client.get_default_client()
    assert isinstance(client, llm_client.ControlPlaneLLMClient)
