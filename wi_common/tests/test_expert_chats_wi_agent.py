"""The chat with the Wi agent in the app (wi_web_service/expert_chats/wi_agent.py,
E18) against a disposable Postgres, with wi-super-root faked at the edge
(httpx.MockTransport): the flag, the history passed through (and nothing more
than the declared fields), the Wi row's real last message, and a message
answered in the background over the event stream - typing, the user's bubble
done or failed (agent_busy), Wi's replies - sent once per client_id.
"""
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from wi_common.tests.test_expert_chats_api import _as, _world
from wi_common.tests.test_expert_chats_open import TOKEN, _consumer, _open, _seed, chats_on  # noqa: F401 - fixtures
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_web_service.config import get_settings
from wi_web_service.expert_chats import wi_agent

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _wire(id_, role, text, at=T0, **extra):
    return {"id": id_, "role": role, "text_md": text, "at": at.isoformat() if at else None,
            "at_exact": role == "user", **extra}


class SuperRoot:
    """wi-super-root's two internal endpoints, faked: records every request."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.history = {"messages": [], "has_more": False, "next_before": None, "older_summarized": False}
        self.turn: dict | int = {}
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("unreachable", request=request)
        if request.url.path.startswith("/internal/agent/history/"):
            limit = int(request.url.params.get("limit", "50"))
            page = dict(self.history, messages=self.history["messages"][-limit:])
            return httpx.Response(200, json=page)
        if request.url.path == "/internal/agent/message":
            if isinstance(self.turn, int):
                return httpx.Response(self.turn, json={"detail": {"code": "x"}})
            return httpx.Response(200, json=self.turn)
        return httpx.Response(404)


@pytest.fixture
def super_root(monkeypatch):
    fake = SuperRoot()
    monkeypatch.setattr(wi_agent, "_transport", [httpx.MockTransport(fake)])
    return fake


@pytest.fixture
def wi_on(monkeypatch, chats_on):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "expert_chat_wi_agent_enabled", True)
    return chats_on


@pytest.fixture
def wi_jobs(monkeypatch):
    """The background turns, recorded instead of started (run by hand)."""
    jobs: list = []
    monkeypatch.setattr(wi_agent, "spawn", jobs.append)
    return jobs


def _events(fake_redis, user):
    """(event, data) published to this user's channel, in order."""
    found = []
    for channel, frame in fake_redis.published:
        if channel == f"chat-events:{user.id}":
            event, data = frame.split("\n")[:2]
            found.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return found


def _user(live_db, n=1):  # noqa: F811
    return live_db.user(name="Ana Ruiz", phone_number=f"+1555019{n:04d}")


# ---------------------------------------------------------------- the flag

@requires_db
def test_off_the_chat_is_a_404_and_the_row_keeps_its_fixed_preview(live_db, client, chats_on, super_root):  # noqa: F811
    me = _as(client, _user(live_db))
    for response in (me.get("/api/chats/wi/messages"),
                     me.post("/api/chats/wi/messages", json={"client_id": "c1", "text": "hi"})):
        assert response.status_code == 404 and response.json() == {"detail": {"code": "wi_agent_disabled"}}
    [wi] = me.get("/api/chats").json()["chats"]
    assert wi["last_message"] == {"preview": "Ask me anything", "sender": "wi", "at": None, "ticks": None}
    assert super_root.requests == []


@requires_db
def test_with_the_chats_off_the_wi_routes_do_not_exist(live_db, client, monkeypatch, super_root):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "expert_chat_wi_agent_enabled", True)
    me = _as(client, _user(live_db))
    assert me.get("/api/chats/wi/messages").json() == {"detail": "Not Found"}


@requires_db
def test_the_wi_routes_need_a_session(live_db, client, wi_on, super_root):  # noqa: F811
    assert client.get("/api/chats/wi/messages").status_code == 401
    assert client.post("/api/chats/wi/messages", json={"client_id": "c1", "text": "hi"}).status_code == 401


# ---------------------------------------------------------------- history

@requires_db
def test_the_history_is_the_users_own_and_carries_only_the_declared_fields(live_db, client, wi_on, super_root):  # noqa: F811
    user = _user(live_db)
    super_root.history["messages"] = [
        _wire("h1", "user", "What's on tomorrow?", from_number="15550190001"),
        _wire("a1", "wi", "Two meetings.", buttons=[{"id": "plan:make", "title": "Make it a plan"}], notes="secret"),
    ]
    response = _as(client, user).get("/api/chats/wi/messages?before=x1&limit=20")
    assert response.status_code == 200
    body = response.json()
    assert [m["text_md"] for m in body["messages"]] == ["What's on tomorrow?", "Two meetings."]
    assert "from_number" not in body["messages"][0] and "notes" not in body["messages"][1]
    assert body["messages"][1]["buttons"] == [{"id": "plan:make", "title": "Make it a plan"}]
    [request] = super_root.requests
    assert request.url.path == f"/internal/agent/history/{user.id}"     # from the session, never the request
    assert dict(request.url.params) == {"limit": "20", "before": "x1"}
    assert request.headers["X-Service-Token"] == TOKEN


@requires_db
def test_the_history_when_the_agent_is_unreachable(live_db, client, wi_on, super_root):  # noqa: F811
    super_root.down = True
    me = _as(client, _user(live_db))
    response = me.get("/api/chats/wi/messages")
    assert response.status_code == 502 and response.json() == {"detail": {"code": "agent_unavailable"}}
    # The list still answers, with the fixed preview.
    assert me.get("/api/chats").json()["chats"][0]["last_message"]["preview"] == "Ask me anything"


@requires_db
def test_the_wi_row_shows_the_real_last_message_and_sorts_by_it(live_db, client, wi_on, super_root):  # noqa: F811
    world = _world(live_db, client, wi_on)
    me = _as(client, world.consumer)
    newer = datetime.now(UTC) + timedelta(minutes=5)
    super_root.history["messages"] = [_wire("h1", "user", "hi", T0), _wire("a1", "wi", "**Hello** there", newer)]
    chats = me.get("/api/chats").json()["chats"]
    assert [c["id"] for c in chats] == ["wi", world.chat]
    assert chats[0]["last_message"]["preview"] == "Hello there" and chats[0]["last_message"]["sender"] == "wi"
    super_root.history["messages"] = [_wire("a2", "wi", "Connect here: https://x.test/connect/whatsapp#tok", newer,
                                            cards=[{"type": "action", "action": "connect_google", "title": "Connect Google"}])]
    assert me.get("/api/chats").json()["chats"][0]["last_message"]["preview"] == "Connect Google"   # never the link
    super_root.history["messages"] = []
    assert [c["id"] for c in me.get("/api/chats").json()["chats"]] == [world.chat, "wi"]   # empty: last, fixed preview


# ---------------------------------------------------------------- sending

def _turn(user_text="What's on tomorrow?"):
    return {"status": "ok", "user_message": _wire("h9", "user", user_text, source="typed"),
            "messages": [_wire("a9", "wi", "Two meetings.", buttons=[{"id": "oi:0123abcd:y", "title": "Yes"}])]}


@requires_db
def test_a_message_is_answered_in_the_background_over_the_stream(live_db, client, wi_on, super_root, wi_jobs, fake_redis):  # noqa: F811
    user = _user(live_db)
    super_root.turn = _turn()
    response = _as(client, user).post("/api/chats/wi/messages", json={"client_id": "c-1", "text": "  What's on tomorrow?  "})
    assert response.status_code == 200
    pending = response.json()
    assert (pending["id"], pending["status"], pending["client_id"], pending["text_md"]) == (
        "web:c-1", "pending", "c-1", "What's on tomorrow?")
    assert super_root.requests == []                     # not in the request: in the background
    [job] = wi_jobs
    run(job())
    [request] = super_root.requests
    assert json.loads(request.content) == {"user_id": str(user.id), "client_id": "c-1", "text": "What's on tomorrow?"}
    assert request.headers["X-Service-Token"] == TOKEN
    events = _events(fake_redis, user)
    assert events[0] == ("typing", {"chat_id": "wi", "who": "wi", "on": True})
    assert ("typing", {"chat_id": "wi", "who": "wi", "on": False}) in events
    messages = [data["message"] for event, data in events if event == "message"]
    assert [(m["id"], m["status"], m["client_id"]) for m in messages] == [("h9", "done", "c-1"), ("a9", "done", None)]
    assert all(data["chat_id"] == "wi" for event, data in events if event == "message")
    [(_, row)] = [e for e in events if e[0] == "chat"]
    assert row["chat"]["id"] == "wi" and row["chat"]["last_message"]["preview"] == "Two meetings."


@requires_db
def test_the_same_client_id_is_sent_once(live_db, client, wi_on, super_root, wi_jobs):  # noqa: F811
    me = _as(client, _user(live_db))
    for _ in range(2):
        assert me.post("/api/chats/wi/messages", json={"client_id": "c-1", "text": "hi"}).status_code == 200
    assert len(wi_jobs) == 1


@requires_db
@pytest.mark.parametrize(("status", "error"), [(409, "agent_busy"), (500, "failed"), (None, "failed")])
def test_a_message_the_agent_could_not_take_comes_back_failed(  # noqa: PLR0913
    live_db, client, wi_on, super_root, wi_jobs, fake_redis, status, error,  # noqa: F811
):
    user = _user(live_db)
    if status is None:
        super_root.down = True
    else:
        super_root.turn = status
    _as(client, user).post("/api/chats/wi/messages", json={"client_id": "c-2", "text": "hi"})
    run(wi_jobs[0]())
    [failed] = [data["message"] for event, data in _events(fake_redis, user) if event == "message"]
    assert (failed["id"], failed["status"], failed["error"], failed["client_id"]) == ("web:c-2", "failed", error, "c-2")


@requires_db
def test_a_tapped_button_is_passed_with_its_title(live_db, client, wi_on, super_root, wi_jobs):  # noqa: F811
    super_root.turn = _turn("Yes")
    response = _as(client, _user(live_db)).post(
        "/api/chats/wi/messages", json={"client_id": "c-3", "button_id": "oi:0123abcd:y", "button_title": "Yes"})
    assert response.json()["text_md"] == "Yes" and response.json()["source"] == "tap"
    run(wi_jobs[0]())
    sent = json.loads(super_root.requests[0].content)
    assert sent["button_id"] == "oi:0123abcd:y" and sent["button_title"] == "Yes" and "text" not in sent


@requires_db
@pytest.mark.parametrize(("body", "field"), [
    ({"client_id": "c", "text": "  "}, "text"),
    ({"client_id": "c"}, "text"),
    ({"client_id": "c", "text": "hi", "button_id": "plan:make"}, "text"),
    ({"client_id": "c", "text": "x" * 4001}, "text"),
    ({"client_id": " ", "text": "hi"}, "client_id"),
    ({"client_id": "c" * 65, "text": "hi"}, "client_id"),
])
def test_exactly_one_of_text_or_button(live_db, client, wi_on, super_root, wi_jobs, body, field):  # noqa: F811
    response = _as(client, _user(live_db)).post("/api/chats/wi/messages", json=body)
    assert response.status_code == 422 and response.json() == {"detail": {"code": "validation", "field": field}}
    assert wi_jobs == []


@requires_db
def test_unknown_fields_are_refused(live_db, client, wi_on, super_root, wi_jobs):  # noqa: F811
    response = _as(client, _user(live_db)).post(
        "/api/chats/wi/messages", json={"client_id": "c", "text": "hi", "user_id": str(uuid.uuid4())})
    assert response.status_code == 422 and wi_jobs == []
