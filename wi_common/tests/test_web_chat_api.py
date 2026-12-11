"""/api/chat/* (wi_web_service/api/chat.py) end to end through the real
FastAPI app against a disposable Postgres: only a signed-in user reaches it,
each call goes to wi-super-root's /internal/web/* as that user with the
service token, and failures come back as a plain "try again". wi-super-root
is faked with httpx.MockTransport."""
import json

import httpx
import pytest

from wi_common.tests.test_web_live_db import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_web_service.api import chat

PHONE = "+918000000002"


@pytest.fixture
def asha(live_db):  # noqa: F811
    return live_db.user(name="Asha", phone_number=PHONE)


@pytest.fixture
def signed_in(client, asha):  # noqa: F811
    return sign_in(client, asha.id)


@pytest.fixture
def super_root(monkeypatch):
    calls: list[httpx.Request] = []
    replies = {"status": 200, "body": {"messages": [{"text": "Hi", "buttons": []}]}}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(replies["status"], json=replies["body"])

    real = httpx.AsyncClient

    def fake_client(**kwargs):
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(chat.httpx, "AsyncClient", fake_client)
    monkeypatch.setattr(chat, "service_headers", lambda: {"X-Service-Token": "test-token"})
    return calls, replies


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/chat/messages"), ("POST", "/api/chat/messages"), ("GET", "/api/chat/waiting"),
])
@requires_db
def test_every_chat_route_needs_a_session(client, live_db, method, path):  # noqa: F811
    assert client.request(method, path, json={"text": "hi"}).status_code == 401


@requires_db
def test_a_message_goes_to_super_root_as_the_signed_in_user(signed_in, asha, super_root):
    calls, _ = super_root
    response = signed_in.post("/api/chat/messages", json={"text": "book a table"})
    assert response.status_code == 200 and response.json() == {"messages": [{"text": "Hi", "buttons": []}]}
    [request] = calls
    assert request.method == "POST" and request.url.path == "/internal/web/messages"
    assert json.loads(request.content) == {"user_id": str(asha.id), "text": "book a table"}
    assert request.headers.get("x-service-token") == "test-token"


@requires_db
def test_history_and_waiting_are_read_for_the_signed_in_user(signed_in, asha, super_root):
    calls, replies = super_root
    replies["body"] = {"messages": []}
    assert signed_in.get("/api/chat/messages").status_code == 200
    replies["body"] = {"items": []}
    assert signed_in.get("/api/chat/waiting").json() == {"items": []}
    assert [c.url.path for c in calls] == [f"/internal/web/messages/{asha.id}", f"/internal/web/waiting/{asha.id}"]


@requires_db
def test_an_empty_or_huge_message_is_refused_before_any_call(signed_in, super_root):
    calls, _ = super_root
    assert signed_in.post("/api/chat/messages", json={"text": ""}).status_code == 422
    assert signed_in.post("/api/chat/messages", json={"text": "x" * 4001}).status_code == 422
    assert calls == []


@requires_db
def test_no_whatsapp_number_and_failures_are_reported_plainly(signed_in, super_root):
    _, replies = super_root
    replies["status"], replies["body"] = 409, {"detail": "no_whatsapp"}
    response = signed_in.post("/api/chat/messages", json={"text": "hi"})
    assert response.status_code == 409 and response.json()["detail"] == {"code": "no_whatsapp"}
    replies["status"] = 500
    response = signed_in.get("/api/chat/waiting")
    assert response.status_code == 503 and response.json()["detail"] == chat.UNAVAILABLE


@requires_db
def test_too_many_messages_in_a_minute_are_refused(signed_in, super_root, monkeypatch):
    monkeypatch.setattr(chat, "MESSAGES_PER_MINUTE", 2)
    codes = [signed_in.post("/api/chat/messages", json={"text": "hi"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
