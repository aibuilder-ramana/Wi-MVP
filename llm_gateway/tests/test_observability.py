"""Error tracking stays off without SENTRY_DSN and never ships message text."""
from llm_gateway import observability


def test_without_a_dsn_nothing_starts(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(observability, "_initialised", False)
    assert observability.init_error_tracking("test") is False


def test_events_lose_request_data_local_variables_and_extras():
    event = {
        "request": {"url": "/webhooks/whatsapp-meta", "data": "message text", "cookies": "c", "headers": {"x": 1}, "query_string": "q"},
        "exception": {"values": [{"stacktrace": {"frames": [{"function": "f", "vars": {"content": "email body"}}]}}]},
        "extra": {"payload": "email body"},
    }
    out = observability._scrub(event, {})
    assert out["request"] == {"url": "/webhooks/whatsapp-meta"}
    assert out["exception"]["values"][0]["stacktrace"]["frames"][0] == {"function": "f"}
    assert "extra" not in out


def test_a_link_token_in_the_request_url_is_masked():
    event = {"request": {"url": "https://beta.getwi.app/c/AbCdEfGhIjKlMnOpQrStUv"}}
    assert observability._scrub(event, {})["request"]["url"] == "https://beta.getwi.app/c/<redacted>"
