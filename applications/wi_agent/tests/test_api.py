import os

from wi_agent import api


def test_configure_sets_bridge_url_env_var(monkeypatch):
    monkeypatch.delenv("WI_BRIDGE_URL", raising=False)
    try:
        api.configure(bridge_url="http://10.0.2.2:3001")
        assert os.environ["WI_BRIDGE_URL"] == "http://10.0.2.2:3001"
    finally:
        # configure() writes os.environ directly (that's its job), so
        # monkeypatch never saw this mutation to auto-revert it — clean up
        # by hand or it leaks into later tests in the same process.
        os.environ.pop("WI_BRIDGE_URL", None)


def test_configure_with_no_url_leaves_env_untouched(monkeypatch):
    monkeypatch.delenv("WI_BRIDGE_URL", raising=False)
    api.configure(bridge_url=None)
    assert "WI_BRIDGE_URL" not in os.environ

    monkeypatch.setenv("WI_BRIDGE_URL", "http://existing:3001")
    api.configure(bridge_url="")
    assert os.environ["WI_BRIDGE_URL"] == "http://existing:3001"


def test_configure_sets_control_plane_env_vars(monkeypatch):
    for key in ("WI_CONTROL_PLANE_URL", "WI_CONTROL_PLANE_PAIR_ID", "WI_CONTROL_PLANE_MOBILE_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    try:
        api.configure(
            control_plane_url="https://connect.getwi.app",
            control_plane_pair_id="pair_4dcec725200f78e6",
            control_plane_mobile_token="mws_test",
        )
        assert os.environ["WI_CONTROL_PLANE_URL"] == "https://connect.getwi.app"
        assert os.environ["WI_CONTROL_PLANE_PAIR_ID"] == "pair_4dcec725200f78e6"
        assert os.environ["WI_CONTROL_PLANE_MOBILE_TOKEN"] == "mws_test"
    finally:
        for key in ("WI_CONTROL_PLANE_URL", "WI_CONTROL_PLANE_PAIR_ID", "WI_CONTROL_PLANE_MOBILE_TOKEN"):
            os.environ.pop(key, None)


def test_run_prompt_sends_raw_text_and_cleans_markdown(monkeypatch):
    class _FakeClient:
        def complete(self, system, user_prompt, max_tokens=400):
            assert "Riya" in system
            # Regression check: run_prompt must NOT use build_system_prompt's
            # brief-fabrication instruction — a real "Tellapur" chat question
            # once came back with an invented meeting because it did.
            assert "invent plausible" not in system.lower()
            assert user_prompt == "What's the weather like?"
            return "**Sunny** and warm today."

    # Bypasses the module-level _client singleton (memoized across the whole
    # test process) so this test doesn't depend on env vars or test order.
    monkeypatch.setattr(api, "_get_client", lambda: _FakeClient())
    assert api.run_prompt("What's the weather like?", "Riya") == "Sunny and warm today."


def test_run_prompt_streaming_forwards_deltas_to_kotlin_style_callback(monkeypatch):
    class _FakeStreamingClient:
        def complete_stream(self, system, user_prompt, on_delta, max_tokens=400):
            assert "Riya" in system
            assert "invent plausible" not in system.lower()
            assert user_prompt == "Tell me about Tellapur."
            on_delta("Tellapur")
            on_delta(" is a real place.")
            return "**Tellapur** is a real place."

    # Mirrors the shape Chaquopy hands run_prompt_streaming from Kotlin: a
    # plain object with a named onDelta(String) method, not a Python
    # callable — see PythonBridge.kt's runPromptStreaming.
    class _FakeKotlinCallback:
        def __init__(self):
            self.received = []

        def onDelta(self, delta):
            self.received.append(delta)

    monkeypatch.setattr(api, "_get_client", lambda: _FakeStreamingClient())
    callback = _FakeKotlinCallback()
    result = api.run_prompt_streaming("Tell me about Tellapur.", "Riya", callback)
    assert callback.received == ["Tellapur", " is a real place."]
    # Markdown cleanup only applies to the final returned text, not deltas.
    assert result == "Tellapur is a real place."
