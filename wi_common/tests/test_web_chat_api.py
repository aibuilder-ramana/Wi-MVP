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


@requires_db
def test_without_a_session_the_chat_routes_show_nothing_of_anyone(client, live_db, monkeypatch):  # noqa: F811
    """A visitor gets the chat page (owner, 2026-12-16: free messages, then
    sign up with WhatsApp): empty reads, and with no free messages sending
    asks to sign up - never someone's account."""
    from wi_web_service.config import get_settings

    monkeypatch.setattr(get_settings().app, "guest_free_messages", 0)
    assert client.get("/api/chat/messages").json() == {"messages": []}
    assert client.get("/api/chat/waiting").json() == {"items": []}
    sent = client.post("/api/chat/messages", json={"text": "hi"})
    assert sent.status_code == 403 and sent.json()["detail"]["code"] == "sign_in_required"


@requires_db
def test_a_message_goes_to_super_root_as_the_signed_in_user(signed_in, asha, super_root):
    calls, _ = super_root
    response = signed_in.post("/api/chat/messages", json={"text": "book a table"})
    assert response.status_code == 200 and response.json() == {"messages": [{"text": "Hi", "buttons": []}]}
    [request] = calls
    assert request.method == "POST" and request.url.path == "/internal/web/messages"
    assert json.loads(request.content) == {"user_id": str(asha.id), "text": "book a table", "chat_id": None,
                                          "new_chat": False}
    assert request.headers.get("x-service-token") == "test-token"


@requires_db
def test_history_and_waiting_are_read_for_the_signed_in_user(signed_in, asha, super_root):
    calls, replies = super_root
    replies["body"] = {"messages": []}
    assert signed_in.get("/api/chat/messages").json() == {"messages": []}      # the user's one web chat
    replies["body"] = {"items": []}
    assert signed_in.get("/api/chat/waiting").json() == {"items": []}
    assert [c.url.path for c in calls] == [f"/internal/web/messages/{asha.id}", f"/internal/web/waiting/{asha.id}"]
    assert "chat" not in calls[0].url.params      # super-root picks the one web chat


@requires_db
def test_an_empty_or_huge_message_is_refused_before_any_call(signed_in, super_root):
    calls, _ = super_root
    assert signed_in.post("/api/chat/messages", json={"text": ""}).status_code == 422
    assert signed_in.post("/api/chat/messages", json={"text": "x" * 4001}).status_code == 422
    assert calls == []


@requires_db
def test_failures_are_reported_plainly(signed_in, super_root):
    _, replies = super_root
    replies["status"] = 500
    response = signed_in.get("/api/chat/waiting")
    assert response.status_code == 503 and response.json()["detail"] == chat.UNAVAILABLE


@requires_db
def test_too_many_messages_in_a_minute_are_refused(signed_in, super_root, monkeypatch):
    monkeypatch.setattr(chat, "MESSAGES_PER_MINUTE", 2)
    codes = [signed_in.post("/api/chat/messages", json={"text": "hi"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# --- the expert card (expert_gate/suggest.py) ------------------------------------------------

# The real class, kept before the super_root fixture replaces httpx.AsyncClient for the test.
RealAsyncClient = httpx.AsyncClient

CARD = {"expert_id": "8a898f80-f1e7-4c9a-bdf1-21ed0b621996", "name": "Meera Iyer", "first_name": "Meera",
        "headline": "Demo expert", "initials": "MI", "reason": "Desk back pain is her focus.", "price": "₹800",
        "duration_minutes": 30}


@pytest.fixture
def expert_server():
    """wi-expert answering the card routes; `seen` records what it was asked."""
    from wi_common.security.gate import EXPERT_SUGGEST_PATH, EXPERT_SUGGESTIONS_PATH, answer_digest
    from wi_web_service.experts.gate.proxy import use_client

    state = {"pick": True, "seen": [], "asked": [], "digest": answer_digest("Hi")}

    def answer(request: httpx.Request) -> httpx.Response:
        state["seen"].append((request.url.path, request.headers.get("x-wi-user-id")))
        if request.url.path == EXPERT_SUGGEST_PATH:
            body = json.loads(request.content)
            state["asked"].append(body["question"])
            picked = {**CARD, "answer_digest": answer_digest(body["answer"])} if state["pick"] else None
            # wi-expert answers JSON null when nobody fits.
            return httpx.Response(200, content=json.dumps(picked).encode(), headers={"content-type": "application/json"})
        if request.url.path == EXPERT_SUGGESTIONS_PATH:
            return httpx.Response(200, json={"cards": [{**CARD, "answer_digest": state["digest"]}]})
        return httpx.Response(404, json={"detail": "Not Found"})

    previous = use_client(RealAsyncClient(transport=httpx.MockTransport(answer), base_url="http://wi-expert"))
    yield state
    use_client(previous)


def _researched(replies, question="my lower back hurts after sitting; 3 weeks; better when I walk"):
    """super-root's answer on a turn where get_answer decided "research"."""
    replies["body"] = {"messages": [{"text": "Hi", "buttons": []}], "recommend_expert": True, "question": question}


@requires_db
def test_after_research_a_fitting_expert_comes_under_the_members_answer(signed_in, asha, super_root, expert_server):
    _, replies = super_root
    _researched(replies)
    body = signed_in.post("/api/chat/messages", json={"text": "3 weeks, better when I walk"}).json()
    assert body["messages"][-1]["expert"]["first_name"] == "Meera"
    assert "recommend_expert" not in body and "question" not in body
    assert ("/internal/experts/suggest", str(asha.id)) in expert_server["seen"]
    # Matched on the complete question (asked + clarified), not the last message alone.
    assert expert_server["asked"][-1] == "my lower back hurts after sitting; 3 weeks; better when I walk"


@requires_db
def test_the_card_is_kept_under_the_answer_as_the_history_shows_it(signed_in, asha, super_root, expert_server):
    """Live 2026-12-15: a test note sent after a long answer became the card's key,
    and the history (which never keeps the note) lost the card."""
    _, replies = super_root
    replies["body"] = {"messages": [{"text": "The long answer", "buttons": []}, {"text": "score 0.8", "buttons": []}],
                       "recommend_expert": True, "question": "q", "answer": "The long answer"}
    from wi_common.security.gate import answer_digest

    body = signed_in.post("/api/chat/messages", json={"text": "x"}).json()
    assert body["messages"][-1]["expert"]["answer_digest"] == answer_digest("The long answer")
    assert "answer" not in body


@requires_db
def test_no_research_no_expert_and_wi_expert_is_not_asked(signed_in, asha, super_root, expert_server):
    """A greeting, a task, or a clarifying question still open: get_answer did not decide research."""
    assert signed_in.post("/api/chat/messages", json={"text": "my back hurts"}).json() == {
        "messages": [{"text": "Hi", "buttons": []}]}
    assert not any(path == "/internal/experts/suggest" for path, _ in expert_server["seen"])


@requires_db
def test_no_fit_no_card_but_stay_tuned(signed_in, asha, super_root, expert_server):
    """Owner, 2026-12-15: important enough for an expert, but nobody listed fits."""
    from wi_common.security.gate import NO_EXPERT_YET

    calls, replies = super_root
    _researched(replies)
    replies["body"]["chat"] = {"id": "0b9a3f3e-2c1d-4c8f-9a7b-1e2d3c4b5a69"}
    expert_server["pick"] = False
    body = signed_in.post("/api/chat/messages", json={"text": "hi"}).json()
    assert body["messages"] == [{"text": "Hi", "buttons": [], "no_expert": NO_EXPERT_YET}]
    # Kept in that chat, so a reload shows it again.
    [note] = [c for c in calls if c.url.path == "/internal/web/no-expert"]
    assert json.loads(note.content) == {"user_id": str(asha.id), "chat_id": "0b9a3f3e-2c1d-4c8f-9a7b-1e2d3c4b5a69"}


@requires_db
def test_the_history_shows_the_kept_note_under_its_answer(signed_in, asha, super_root, expert_server):
    from wi_common.security.gate import NO_EXPERT_YET

    _, replies = super_root
    replies["body"] = {"messages": [{"role": "user", "text": "q", "at": None},
                                    {"role": "wi", "text": "The answer", "at": None},
                                    {"role": "wi", "text": NO_EXPERT_YET, "at": None}]}
    messages = signed_in.get("/api/chat/messages").json()["messages"]
    assert [(m["role"], m["text"], m.get("no_expert")) for m in messages] == [
        ("user", "q", None), ("wi", "The answer", NO_EXPERT_YET)]


@requires_db
def test_the_history_shows_the_card_again_under_the_same_answer(signed_in, asha, super_root, expert_server):
    _, replies = super_root
    replies["body"] = {"messages": [{"role": "user", "text": "my back hurts", "at": None},
                                    {"role": "wi", "text": "Hi", "at": None},
                                    {"role": "wi", "text": "Something else", "at": None}]}
    messages = signed_in.get("/api/chat/messages?conversation=0b9a3f3e-2c1d-4c8f-9a7b-1e2d3c4b5a69").json()["messages"]
    assert [("expert" in m) for m in messages] == [False, True, False]


@requires_db
def test_an_unreachable_expert_server_never_breaks_the_chat(signed_in, asha, super_root):
    # The conftest's wi-expert answers 404 to the card routes.
    _researched(super_root[1])
    assert signed_in.post("/api/chat/messages", json={"text": "x"}).json() == {"messages": [{"text": "Hi", "buttons": []}]}



# --- several web chats (one per problem) ------------------------------------------------------

@requires_db
def test_a_message_goes_into_the_chosen_chat(signed_in, asha, super_root):
    calls, _ = super_root
    chat = "0b9a3f3e-2c1d-4c8f-9a7b-1e2d3c4b5a69"
    signed_in.post("/api/chat/messages", json={"text": "more", "conversation": chat})
    assert json.loads(calls[-1].content)["chat_id"] == chat


@requires_db
def test_the_chats_are_listed_and_one_is_renamed_for_the_signed_in_user(signed_in, asha, super_root):
    calls, replies = super_root
    replies["body"] = {"chats": [{"id": "c1", "title": "Back pain"}]}
    assert signed_in.get("/api/chat/conversations").json() == {"chats": [{"id": "c1", "title": "Back pain"}]}
    chat = "0b9a3f3e-2c1d-4c8f-9a7b-1e2d3c4b5a69"
    replies["body"] = {"id": chat, "title": "My back"}
    assert signed_in.patch(f"/api/chat/conversations/{chat}", json={"title": "My back"}).json()["title"] == "My back"
    assert [c.url.path for c in calls] == [f"/internal/web/chats/{asha.id}", f"/internal/web/chats/{asha.id}/{chat}"]
    assert json.loads(calls[-1].content) == {"title": "My back"}


@requires_db
def test_someone_elses_chat_is_not_found(signed_in, asha, super_root):
    _, replies = super_root
    replies["status"], replies["body"] = 404, {"detail": "no such chat"}
    assert signed_in.get("/api/chat/messages?conversation=0b9a3f3e-2c1d-4c8f-9a7b-1e2d3c4b5a69").status_code == 404
