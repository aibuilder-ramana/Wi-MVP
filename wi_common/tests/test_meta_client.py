"""MetaWhatsAppClient (wi_meta/client.py) against a fake Graph API.

HTTP is mocked at the transport boundary: httpx.post is swapped for a real
httpx.Client whose transport is an httpx.MockTransport, so every request is
built, encoded and parsed exactly as in production - only the network is fake.
Nothing here ever reaches graph.facebook.com.

Covers both send paths: the checked one (every outcome is Sent, Rejected or
Unknown - what the Nudges delivery worker's retry policy rests on) and the
older unchecked one (a wamid or None).
"""
import json

import httpx
import pytest

from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Rejected, Sent, Unknown
from wi_meta import client as meta_client

PHONE_ID = "1099"
TOKEN = "test-access-token"


def _client(token=TOKEN, phone_id=PHONE_ID, api_version="v24.0"):
    return MetaWhatsAppClient(
        MetaWhatsAppConfig(access_token=token, phone_number_id=phone_id, api_version=api_version)
    )


class FakeGraph:
    """Records every request; answers with whatever `respond` returns."""

    def __init__(self, respond):
        self.respond = respond
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.respond(request)

    @property
    def last_json(self):
        return json.loads(self.requests[-1].content)


@pytest.fixture
def graph(monkeypatch):
    """Install a FakeGraph behind httpx.post; tests set .respond."""
    fake = FakeGraph(lambda request: httpx.Response(200, json={"messages": [{"id": "wamid.OK"}]}))

    def post(url, *, headers=None, json=None, timeout=None):
        with httpx.Client(transport=httpx.MockTransport(fake.handler), timeout=timeout) as client:
            return client.post(url, headers=headers, json=json)

    monkeypatch.setattr(meta_client.httpx, "post", post)
    return fake


def _raise(error):
    def respond(request):
        raise error
    return respond


# ------------------------------------------------------------ request shape

def test_requests_go_to_the_configured_phone_number_with_a_bearer_token(graph):
    assert _client(api_version="v99.0").send_text_checked("15550001111", "hi") == Sent("wamid.OK")
    request = graph.requests[0]
    assert request.method == "POST"
    assert str(request.url) == f"https://graph.facebook.com/v99.0/{PHONE_ID}/messages"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Content-Type"] == "application/json"


def test_reply_buttons_payload(graph):
    buttons = [{"id": "yes:1", "title": "Yes"}, {"id": "no:1", "title": "No"}]
    assert _client().send_reply_buttons("1555", "Remind you?", buttons) == Sent("wamid.OK")
    body = graph.last_json
    assert body["type"] == "interactive"
    assert body["interactive"]["type"] == "button"
    assert body["interactive"]["body"] == {"text": "Remind you?"}
    assert body["interactive"]["action"]["buttons"] == [
        {"type": "reply", "reply": {"id": "yes:1", "title": "Yes"}},
        {"type": "reply", "reply": {"id": "no:1", "title": "No"}},
    ]


@pytest.mark.parametrize("buttons", [
    [],
    [{"id": str(i), "title": "x"} for i in range(4)],
    [{"id": "1", "title": "x" * 21}],
])
def test_reply_button_limits_are_enforced_before_anything_is_sent(graph, buttons):
    with pytest.raises(ValueError):
        _client().send_reply_buttons("1555", "hi", buttons)
    assert graph.requests == []


def test_a_twenty_character_button_title_is_allowed(graph):
    assert isinstance(_client().send_reply_buttons("1555", "hi", [{"id": "1", "title": "x" * 20}]), Sent)


def test_template_without_params_or_buttons_sends_no_components(graph):
    _client().send_template("1555", "wi_hello", "en_US", [])
    assert graph.last_json["template"] == {"name": "wi_hello", "language": {"code": "en_US"}, "components": []}


def test_template_with_body_params_and_quick_replies(graph):
    _client().send_template("1555", "wi_nudge", "en", ["Call Mom", "5pm"], ["done:1", "snooze:1"])
    components = graph.last_json["template"]["components"]
    assert components[0] == {
        "type": "body",
        "parameters": [{"type": "text", "text": "Call Mom"}, {"type": "text", "text": "5pm"}],
    }
    assert components[1:] == [
        {"type": "button", "sub_type": "quick_reply", "index": "0", "parameters": [{"type": "payload", "payload": "done:1"}]},
        {"type": "button", "sub_type": "quick_reply", "index": "1", "parameters": [{"type": "payload", "payload": "snooze:1"}]},
    ]


def test_carousel_template_payload(graph):
    cards = [
        {"image_url": "https://img/1.png", "body_params": ["Alice", "PM"], "url_param": "alice"},
        {"image_url": "https://img/2.png", "body_params": ["Bob", "Eng"], "url_param": "bob"},
    ]
    assert _client().send_carousel_template("1555", "wi_experts", "en", cards, ["Here are two"]) == Sent("wamid.OK")
    components = graph.last_json["template"]["components"]
    assert components[0] == {"type": "body", "parameters": [{"type": "text", "text": "Here are two"}]}
    carousel = components[1]
    assert carousel["type"] == "carousel"
    assert [card["card_index"] for card in carousel["cards"]] == [0, 1]
    header, body, button = carousel["cards"][1]["components"]
    assert header == {"type": "header", "parameters": [{"type": "image", "image": {"link": "https://img/2.png"}}]}
    assert body == {"type": "body", "parameters": [{"type": "text", "text": "Bob"}, {"type": "text", "text": "Eng"}]}
    assert button == {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "bob"}]}


def test_carousel_template_without_body_params_has_only_the_carousel(graph):
    cards = [{"image_url": "u", "body_params": [], "url_param": "p"}] * 2
    _client().send_carousel_template("1555", "wi_experts", "en", cards)
    components = graph.last_json["template"]["components"]
    assert [c["type"] for c in components] == ["carousel"]


def test_otp_template_puts_the_code_in_body_and_copy_code_button(graph):
    assert _client().send_otp_template("1555", "wi_otp", "en", "482913") == Sent("wamid.OK")
    template = graph.last_json["template"]
    assert template["components"] == [
        {"type": "body", "parameters": [{"type": "text", "text": "482913"}]},
        {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "482913"}]},
    ]


def test_url_button_template_sends_only_the_suffix(graph):
    assert _client().send_url_button_template("1555", "wi_connect_google_v1", "en", "tok123") == Sent("wamid.OK")
    assert graph.last_json["template"]["components"] == [
        {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": "tok123"}]},
    ]


# --------------------------------------------------- checked send: outcomes

def test_a_missing_phone_number_id_is_a_permanent_rejection_without_a_request(graph):
    result = _client(phone_id="").send_template("1555", "t", "en", [])
    assert result == Rejected(None, "not_configured", "META_WHATSAPP_ACCESS_TOKEN/PHONE_NUMBER_ID not configured", False)
    assert graph.requests == []


@pytest.mark.parametrize("error", [
    httpx.ConnectError("refused"),
    httpx.ConnectTimeout("connect timed out"),
    httpx.PoolTimeout("pool exhausted"),
])
def test_never_left_the_machine_is_a_retryable_rejection(graph, error):
    graph.respond = _raise(error)
    result = _client().send_otp_template("1555", "wi_otp", "en", "1")
    assert isinstance(result, Rejected)
    assert result.http_status is None
    assert result.code == "connect_error"
    assert result.message == type(error).__name__
    assert result.retryable is True


@pytest.mark.parametrize("error", [
    httpx.ReadTimeout("read timed out"),
    httpx.WriteTimeout("write timed out"),
    httpx.RemoteProtocolError("connection reset"),
    httpx.ReadError("broken pipe"),
])
def test_a_failure_after_the_request_may_have_reached_meta_is_unknown(graph, error):
    graph.respond = _raise(error)
    assert _client().send_url_button_template("1555", "t", "en", "x") == Unknown(type(error).__name__)


@pytest.mark.parametrize("status,error_body,code,retryable", [
    (429, {"error": {"code": 130429, "message": "Rate limit hit"}}, "130429", True),
    (400, {"error": {"code": 131056, "message": "Pair rate limit"}}, "131056", True),
    (400, {"error": {"code": 4, "message": "Too many calls"}}, "4", True),
    (503, {"error": {"code": 2, "message": "Service unavailable"}}, "2", True),
    (400, {"error": {"code": 131047, "message": "Re-engagement message"}}, "131047", False),
    (401, {"error": {"code": 190, "message": "Invalid OAuth access token"}}, "190", False),
    (403, {"error": {"code": 10, "message": "Permission denied"}}, "10", False),
    (400, {"error": {"code": 132001, "message": "Template does not exist"}}, "132001", False),
])
def test_graph_errors_keep_metas_code_and_message(graph, status, error_body, code, retryable):
    graph.respond = lambda request: httpx.Response(status, json=error_body)
    result = _client().send_template("1555", "t", "en", ["x"])
    assert result == Rejected(status, code, error_body["error"]["message"], retryable)


def test_a_bad_token_is_a_permanent_rejection(graph):
    graph.respond = lambda request: httpx.Response(
        401, json={"error": {"message": "Error validating access token", "type": "OAuthException", "code": 190}},
    )
    result = _client(token="expired").send_text_checked("1555", "hi")
    assert isinstance(result, Rejected)
    assert (result.http_status, result.code, result.retryable) == (401, "190", False)


def test_a_non_json_error_body_falls_back_to_the_raw_text(graph):
    graph.respond = lambda request: httpx.Response(502, text="<html>Bad Gateway</html>")
    result = _client().send_text_checked("1555", "hi")
    assert result == Rejected(502, "http_error", "<html>Bad Gateway</html>", True)


def test_the_raw_error_text_is_truncated(graph):
    graph.respond = lambda request: httpx.Response(500, text="x" * 1000)
    result = _client().send_text_checked("1555", "hi")
    assert isinstance(result, Rejected) and len(result.message) == 300


def test_an_error_without_a_code_or_message_still_classifies_by_status(graph):
    graph.respond = lambda request: httpx.Response(400, json={"error": {}})
    result = _client().send_text_checked("1555", "hi")
    assert result == Rejected(400, "http_error", '{"error":{}}', False)


@pytest.mark.parametrize("body", [["unexpected", "list"], {"error": "plain string"}, "just a string"])
def test_a_malformed_json_error_body_is_still_a_rejection_not_a_crash(graph, body):
    graph.respond = lambda request: httpx.Response(400, json=body)
    result = _client().send_text_checked("1555", "hi")
    assert isinstance(result, Rejected)
    assert result.http_status == 400 and result.code == "http_error" and result.retryable is False


@pytest.mark.parametrize("response", [
    httpx.Response(200, json={}),
    httpx.Response(200, json={"messages": []}),
    httpx.Response(200, json={"messages": [{}]}),
    httpx.Response(200, json=["not", "an", "object"]),
    httpx.Response(200, text="not json"),
])
def test_a_success_without_a_message_id_is_unknown(graph, response):
    graph.respond = lambda request: response
    assert _client().send_text_checked("1555", "hi") == Unknown("no_message_id_in_response")


# ----------------------------------------------- unchecked send: wamid/None

def test_text_message_returns_the_wamid(graph):
    graph.respond = lambda request: httpx.Response(200, json={"messages": [{"id": "wamid.TXT"}]})
    assert _client().send_text_message("1555", "hello") == "wamid.TXT"
    assert graph.last_json == {"messaging_product": "whatsapp", "to": "1555", "type": "text", "text": {"body": "hello"}}


@pytest.mark.parametrize("token,phone_id", [("", PHONE_ID), (TOKEN, "")])
def test_unconfigured_unchecked_sends_return_none_without_a_request(graph, token, phone_id):
    assert _client(token=token, phone_id=phone_id).send_text_message("1555", "hi") is None
    assert graph.requests == []


@pytest.mark.parametrize("status", [400, 401, 429, 500])
def test_unchecked_send_errors_return_none(graph, status):
    graph.respond = lambda request: httpx.Response(status, json={"error": {"code": 1, "message": "no"}})
    assert _client().send_text_message("1555", "hi") is None


@pytest.mark.parametrize("body", [{}, {"messages": []}, {"messages": None}])
def test_unchecked_send_without_a_message_returns_none(graph, body):
    graph.respond = lambda request: httpx.Response(200, json=body)
    assert _client().send_text_message("1555", "hi") is None


def test_unchecked_send_lets_a_network_failure_propagate(graph):
    # The unchecked path has no transport-error handling of its own: callers
    # (wi_connectors notifications, wi_super_root meta_tool) wrap it.
    graph.respond = _raise(httpx.ConnectError("refused"))
    with pytest.raises(httpx.ConnectError):
        _client().send_text_message("1555", "hi")


def test_cta_url_card_payload(graph):
    assert _client().send_cta_url_card("1555", "https://img/a.png", "Body", "Open", "https://wa.me/1") == "wamid.OK"
    interactive = graph.last_json["interactive"]
    assert interactive == {
        "type": "cta_url",
        "header": {"type": "image", "image": {"link": "https://img/a.png"}},
        "body": {"text": "Body"},
        "action": {"name": "cta_url", "parameters": {"display_text": "Open", "url": "https://wa.me/1"}},
    }


def test_carousel_message_payload(graph):
    cards = [
        {"image_url": f"https://img/{i}.png", "body_text": f"Card {i}", "button_text": "Chat", "button_url": f"https://wa.me/{i}"}
        for i in range(3)
    ]
    assert _client().send_carousel_message("1555", "Pick one", cards) == "wamid.OK"
    interactive = graph.last_json["interactive"]
    assert interactive["type"] == "carousel"
    assert interactive["body"] == {"text": "Pick one"}
    sent_cards = interactive["action"]["cards"]
    assert [c["card_index"] for c in sent_cards] == [0, 1, 2]
    assert sent_cards[2] == {
        "card_index": 2,
        "type": "cta_url",
        "header": {"type": "image", "image": {"link": "https://img/2.png"}},
        "body": {"text": "Card 2"},
        "action": {"name": "cta_url", "parameters": {"display_text": "Chat", "url": "https://wa.me/2"}},
    }


def test_reply_carousel_message_payload(graph):
    buttons = [{"id": "y", "title": "Yes"}, {"id": "n", "title": "No"}]
    cards = [{"image_url": "https://img/a.png", "body_text": "A", "buttons": buttons}] * 2
    assert _client().send_reply_carousel_message("1555", "Ask them?", cards) == "wamid.OK"
    first = graph.last_json["interactive"]["action"]["cards"][0]
    assert first["type"] == "cta_url"
    assert first["action"] == {"buttons": [
        {"type": "quick_reply", "quick_reply": {"id": "y", "title": "Yes"}},
        {"type": "quick_reply", "quick_reply": {"id": "n", "title": "No"}},
    ]}


def test_typing_indicator_marks_the_message_read(graph):
    graph.respond = lambda request: httpx.Response(200, json={"success": True})
    assert _client().mark_read_with_typing_indicator("wamid.IN") is None
    assert graph.last_json == {
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": "wamid.IN",
        "typing_indicator": {"type": "text"},
    }


def test_typing_indicator_failure_is_swallowed(graph):
    graph.respond = lambda request: httpx.Response(400, json={"error": {"code": 100, "message": "bad id"}})
    assert _client().mark_read_with_typing_indicator("wamid.GONE") is None


def test_cta_url_button_payload_has_no_header_and_keeps_the_whole_url(graph):
    url = "https://beta.getwi.app/connect/whatsapp#abc.123.def"
    assert _client().send_cta_url_button("1555", "Connect your Google account", "Connect Google", url) == "wamid.OK"
    assert graph.last_json["interactive"] == {
        "type": "cta_url",
        "body": {"text": "Connect your Google account"},
        "action": {"name": "cta_url", "parameters": {"display_text": "Connect Google", "url": url}},
    }
