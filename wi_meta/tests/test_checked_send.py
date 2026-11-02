"""Covers MetaWhatsAppClient's checked send path (send_reply_buttons /
send_template): every outcome must be Sent, Rejected or Unknown - the
distinction the Nudges delivery worker's retry/quarantine policy rests on.
"""
import httpx
import pytest

from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Rejected, Sent, Unknown

BUTTONS = [{"id": "nudge:done:1", "title": "Done"}]


def _client(token="t", phone_id="123"):
    return MetaWhatsAppClient(MetaWhatsAppConfig(access_token=token, phone_number_id=phone_id))


def _response(status, body):
    return httpx.Response(status, json=body, request=httpx.Request("POST", "https://graph.facebook.com/x"))


def test_missing_credentials_is_a_permanent_rejection():
    result = _client(token="").send_reply_buttons("1555", "hi", BUTTONS)
    assert isinstance(result, Rejected)
    assert result.code == "not_configured"
    assert result.retryable is False


def test_success_returns_the_wamid(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _response(200, {"messages": [{"id": "wamid.ABC"}]}))
    assert _client().send_reply_buttons("1555", "hi", BUTTONS) == Sent("wamid.ABC")


def test_success_without_a_message_id_is_unknown(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _response(200, {}))
    assert isinstance(_client().send_reply_buttons("1555", "hi", BUTTONS), Unknown)


def test_connect_error_is_retryable_rejection(monkeypatch):
    def boom(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(httpx, "post", boom)
    result = _client().send_reply_buttons("1555", "hi", BUTTONS)
    assert isinstance(result, Rejected) and result.retryable is True


@pytest.mark.parametrize("error", [httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("reset")])
def test_failure_after_the_request_was_written_is_unknown(monkeypatch, error):
    def boom(*a, **k):
        raise error
    monkeypatch.setattr(httpx, "post", boom)
    assert isinstance(_client().send_reply_buttons("1555", "hi", BUTTONS), Unknown)


@pytest.mark.parametrize("status,code,retryable", [
    (500, None, True),
    (429, None, True),
    (400, 130429, True),
    (400, 131047, False),
    (401, 190, False),
])
def test_http_errors_are_classified(monkeypatch, status, code, retryable):
    body = {"error": {"message": "nope", "code": code}} if code else {}
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _response(status, body))
    result = _client().send_reply_buttons("1555", "hi", BUTTONS)
    assert isinstance(result, Rejected)
    assert result.retryable is retryable
    assert result.http_status == status


def test_button_limits_are_enforced_before_any_request(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("must not send"))
    with pytest.raises(ValueError):
        _client().send_reply_buttons("1555", "hi", [{"id": str(i), "title": "x"} for i in range(4)])
    with pytest.raises(ValueError):
        _client().send_reply_buttons("1555", "hi", [{"id": "1", "title": "x" * 21}])


def test_template_payload_shape(monkeypatch):
    sent = {}

    def capture(url, headers, json, timeout):
        sent.update(json)
        return _response(200, {"messages": [{"id": "wamid.T"}]})

    monkeypatch.setattr(httpx, "post", capture)
    result = _client().send_template("1555", "wi_nudge_todo_v1", "en", ["Call Mom"], ["nudge:done:1", "nudge:snz:1", "nudge:ask:1"])
    assert result == Sent("wamid.T")
    template = sent["template"]
    assert template["name"] == "wi_nudge_todo_v1"
    assert template["components"][0] == {"type": "body", "parameters": [{"type": "text", "text": "Call Mom"}]}
    buttons = [c for c in template["components"] if c["type"] == "button"]
    assert [b["index"] for b in buttons] == ["0", "1", "2"]
    assert buttons[0]["parameters"] == [{"type": "payload", "payload": "nudge:done:1"}]


# ------------------------------------------- send_text_checked (deadline suggestions)

def test_checked_text_returns_the_wamid_and_posts_a_plain_text_message(monkeypatch):
    seen = {}

    def post(url, headers=None, json=None, timeout=None):
        seen["json"] = json
        return _response(200, {"messages": [{"id": "wamid.TXT"}]})

    monkeypatch.setattr(httpx, "post", post)
    assert _client().send_text_checked("1555", "hello there") == Sent("wamid.TXT")
    assert seen["json"] == {"messaging_product": "whatsapp", "to": "1555", "type": "text", "text": {"body": "hello there"}}


def test_checked_text_keeps_the_window_closed_error_code(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: _response(400, {"error": {"code": 131047, "message": "Re-engagement"}}))
    result = _client().send_text_checked("1555", "hi")
    assert isinstance(result, Rejected) and result.code == "131047" and result.retryable is False


def test_checked_text_without_credentials_is_a_permanent_rejection():
    result = _client(token="").send_text_checked("1555", "hi")
    assert isinstance(result, Rejected) and result.code == "not_configured" and result.retryable is False


@pytest.mark.parametrize("error,kind", [(httpx.ConnectError("refused"), Rejected), (httpx.ReadTimeout("slow"), Unknown)])
def test_checked_text_separates_never_sent_from_maybe_sent(monkeypatch, error, kind):
    def boom(*a, **k):
        raise error
    monkeypatch.setattr(httpx, "post", boom)
    assert isinstance(_client().send_text_checked("1555", "hi"), kind)
