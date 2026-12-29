"""The website's chat (/internal/web/*, turns.answer_on_web, open_items.
waiting_list): a message typed on the website is answered by the same agent
in the same conversation as WhatsApp, under the same one-turn-at-a-time
lock, and the reply comes back instead of going out on WhatsApp."""
import asyncio
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage

from wi_super_root import internal_api as api
from wi_super_root.agent.waiting import open_items
from wi_super_root.whatsapp import turns
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

PHONE = "+918000000001"


# --- turns.answer_on_web ------------------------------------------------------------

@pytest.fixture
def web(monkeypatch):
    state = SimpleNamespace(ran=[], events=[], delay=0.0, error=None, enabled=True, order=[])
    flags = SimpleNamespace(agent_enabled_for=lambda number: state.enabled)
    monkeypatch.setattr(turns, "get_data_access_settings", lambda: SimpleNamespace(feature_flags=flags))
    monkeypatch.setattr(turns, "get_agent_settings",
                        lambda: SimpleNamespace(agent=SimpleNamespace(turn_timeout_seconds=0.2)))

    async def run_agent(turn, user, flags, outcome):
        state.ran.append((turn.from_number, turn.body))
        state.order.append(("start", turn.body))
        if state.error:
            raise state.error
        await asyncio.sleep(state.delay)
        state.order.append(("end", turn.body))
        outcome.agent_reply = AgentReply([OutboundMessage(f"answer to {turn.body}", [{"id": "oi:abcd1234:y", "title": "Yes"}])])

    async def record(from_number, body, status, duration_ms, error_message, user_id=None):
        state.events.append((from_number, body, status, user_id))

    monkeypatch.setattr(turns, "_run_agent", run_agent)
    monkeypatch.setattr(turns, "_record_agent_event", record)
    return state


def _user():
    return SimpleNamespace(id=uuid.uuid4(), phone_number=PHONE)


async def test_the_answer_comes_back_with_its_buttons_and_nothing_is_sent(web):
    user = _user()
    reply = await turns.answer_on_web(user, "book a table")
    assert [m.text for m in reply.messages] == ["answer to book a table"]
    assert reply.messages[0].buttons == [{"id": "oi:abcd1234:y", "title": "Yes"}]
    assert web.ran == [(PHONE, "book a table")]
    assert web.events == [(PHONE, "book a table", "SUCCESS", user.id)]
    assert turns._not_sent(PHONE, "x") is None


async def test_web_and_whatsapp_turns_for_one_number_never_overlap(web):
    web.delay = 0.05
    user = _user()
    await asyncio.gather(turns.answer_on_web(user, "one"), turns.answer_on_web(user, "two"))
    assert web.order == [("start", "one"), ("end", "one"), ("start", "two"), ("end", "two")]
    assert PHONE not in turns._turn_locks


async def test_an_account_without_a_number_runs_one_turn_at_a_time_by_account(web):
    # Signed in with Google, or a guest: no number for the tools, the lock is the account's.
    web.delay = 0.05
    user = SimpleNamespace(id=uuid.uuid4(), phone_number=None)
    await asyncio.gather(turns.answer_on_web(user, "one"), turns.answer_on_web(user, "two"))
    assert web.order == [("start", "one"), ("end", "one"), ("start", "two"), ("end", "two")]
    assert web.ran == [("", "one"), ("", "two")]
    assert f"web:{user.id}" not in turns._turn_locks


async def test_a_slow_turn_is_stopped_with_the_apology(web):
    web.delay = 1.0
    reply = await turns.answer_on_web(_user(), "slow")
    assert reply.text == turns.TOO_SLOW_MESSAGE
    assert web.events[0][2] == "TIMEOUT"


async def test_a_failed_turn_says_so(web):
    web.error = RuntimeError("boom")
    reply = await turns.answer_on_web(_user(), "x")
    assert reply.text == turns.SOMETHING_WENT_WRONG
    assert web.events[0][2] == "FAILED"


async def test_a_number_without_the_agent_is_told_so(web):
    web.enabled = False
    reply = await turns.answer_on_web(_user(), "x")
    assert reply.text == turns.NOT_YET_AVAILABLE_MESSAGE and web.ran == []


# --- /internal/web/* ----------------------------------------------------------------

@pytest.fixture
def endpoint(monkeypatch):
    state = SimpleNamespace(user=SimpleNamespace(id=uuid.uuid4(), phone_number=PHONE), asked=[], thread=[], waiting=[],
                            chats={}, threads_read=[])

    class _Session:
        """Just enough of a session: the user, and the web chats (problems rows) by id."""
        async def get(self, model, key):
            return state.chats.get(key) if model is api.Problem else state.user

        def add(self, obj):
            obj.id = obj.id or uuid.uuid4()
            state.chats[obj.id] = obj

        async def flush(self):
            return None

    @asynccontextmanager
    async def session():
        yield _Session()

    async def answer(user, text, chat_id=None):
        state.asked.append(text)
        state.answered_in = chat_id
        return AgentReply([OutboundMessage("Sure", [{"id": "oi:abcd1234:y", "title": "Yes"}]), OutboundMessage("More")])

    async def load_thread(graph, thread_id):
        state.threads_read.append(thread_id)
        return state.thread

    async def waiting(user_id):
        return state.waiting

    monkeypatch.setattr(api, "db_manager", SimpleNamespace(session=session))
    monkeypatch.setattr(api, "answer_on_web", answer)
    monkeypatch.setattr(api, "get_agent_graph", lambda: object())
    monkeypatch.setattr(api.memory_context, "load_thread", load_thread)
    monkeypatch.setattr(api.open_items, "waiting_list", waiting)

    async def the_one(user_id):        # the user's one web chat, from the fake rows
        return next((c.id for c in state.chats.values() if c.user_id == user_id), None)

    monkeypatch.setattr(api, "_the_web_chat", the_one)
    return state


async def test_a_first_message_makes_a_new_chat_named_from_it(endpoint):
    body = api.WebMessageRequest(user_id=endpoint.user.id, text="  my lower back hurts after sitting all day at my desk  ")
    out = await api.web_message(body)
    assert out["messages"] == [
        {"text": "Sure", "buttons": [{"id": "oi:abcd1234:y", "title": "Yes"}]},
        {"text": "More", "buttons": []},
    ]
    assert (out["recommend_expert"], out["question"]) == (False, "")
    [chat] = endpoint.chats.values()
    assert out["chat"]["id"] == str(chat.id) and chat.channel == "web" and not chat.title_by_user
    assert chat.title == "my lower back hurts after sitting all…"
    assert endpoint.asked == ["my lower back hurts after sitting all day at my desk"] and endpoint.answered_in == chat.id


async def test_a_message_without_a_chat_continues_the_latest_one_on_the_same_topic(endpoint):
    first = await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="my back hurts"))
    second = await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="and my neck"))
    assert len(endpoint.chats) == 1 and endpoint.answered_in == uuid.UUID(first["chat"]["id"])
    assert second["left"] is None
    history = await api.web_history(endpoint.user.id)
    assert endpoint.threads_read == [f"web-{first['chat']['id']}"] * 2      # the topic check, then the history
    assert history["chat"]["id"] == first["chat"]["id"]


def _topic_says(monkeypatch, found, seen=None):
    async def decide(message, title, recent, *, user_id):
        if seen is not None:
            seen.append((message, title, [e.text for e in recent]))
        return found

    monkeypatch.setattr(api.topic, "decide", decide)


async def test_a_different_topic_starts_a_new_chat_named_for_it_and_says_which_it_left(endpoint, monkeypatch):
    """Owner, 2026-12-29: one topic per web chat; past ones stay in the menu."""
    first = await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="What should my child major in?"))
    endpoint.thread = [HumanMessage("What should my child major in?"), AIMessage("A few quick questions")]
    seen: list = []
    _topic_says(monkeypatch, api.topic.Topic(new=True, title="Goa trip in March"), seen)
    out = await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="plan a goa trip in march",
                                                      chat_id=uuid.UUID(first["chat"]["id"])))
    assert len(endpoint.chats) == 2 and out["chat"]["id"] != first["chat"]["id"]
    assert out["chat"]["title"] == "Goa trip in March" and endpoint.answered_in == uuid.UUID(out["chat"]["id"])
    assert out["left"] == {"id": first["chat"]["id"], "title": "What should my child major in?"}
    assert seen == [("plan a goa trip in march", "What should my child major in?",
                     ["What should my child major in?", "A few quick questions"])]


async def test_a_tapped_button_and_new_conversation_never_ask_about_the_topic(endpoint, monkeypatch):
    first = await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="hi"))
    seen: list = []
    _topic_says(monkeypatch, api.topic.Topic(new=True, title="x"), seen)
    chat_id = uuid.UUID(first["chat"]["id"])
    tapped = await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="oi:abcd1234:y", chat_id=chat_id))
    assert tapped["chat"]["id"] == str(chat_id) and tapped["left"] is None
    fresh = await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="hello again", new_chat=True))
    assert fresh["chat"]["id"] != str(chat_id) and fresh["left"] is None and len(endpoint.chats) == 2
    assert seen == []


async def test_a_message_in_a_chat_goes_into_that_chat_and_someone_elses_is_404(endpoint):
    first = await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="hi"))
    chat_id = uuid.UUID(first["chat"]["id"])
    await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="more", chat_id=chat_id))
    assert endpoint.answered_in == chat_id and len(endpoint.chats) == 1
    endpoint.chats[chat_id].user_id = uuid.uuid4()           # another user's chat
    with pytest.raises(HTTPException) as err:
        await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="x", chat_id=chat_id))
    assert err.value.status_code == 404


async def test_an_account_without_whatsapp_chats_too_and_an_unknown_one_is_404(endpoint):
    # Signed in with Google (or a guest): no number, the same chat.
    endpoint.user = SimpleNamespace(id=uuid.uuid4(), phone_number=None)
    await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="hi"))
    assert endpoint.asked == ["hi"]
    endpoint.user = None
    with pytest.raises(HTTPException) as err:
        await api.web_history(uuid.uuid4())
    assert err.value.status_code == 404


async def _a_chat(endpoint) -> uuid.UUID:
    return uuid.UUID((await api.web_message(api.WebMessageRequest(user_id=endpoint.user.id, text="hi")))["chat"]["id"])


async def test_history_is_one_chats_own_conversation_and_a_new_chat_is_empty(endpoint):
    assert await api.web_history(endpoint.user.id) == {"messages": []}
    chat = await _a_chat(endpoint)
    out = await api.web_history(endpoint.user.id, chat)
    assert endpoint.threads_read == [f"web-{chat}"] and out["chat"]["id"] == str(chat)


async def test_history_shows_words_only_and_leaves_out_button_ids(endpoint):
    endpoint.thread = [HumanMessage("book a table"), AIMessage("Here's my plan"), HumanMessage("oi:abcd1234:y"),
                       AIMessage("Booked")]
    messages = (await api.web_history(endpoint.user.id, await _a_chat(endpoint)))["messages"]
    assert [(m["role"], m["text"]) for m in messages] == [("user", "book a table"), ("wi", "Here's my plan"), ("wi", "Booked")]


async def test_history_keeps_only_the_latest_messages(endpoint):
    endpoint.thread = [HumanMessage(f"m{i}") for i in range(api.WEB_HISTORY_LIMIT + 5)]
    messages = (await api.web_history(endpoint.user.id, await _a_chat(endpoint)))["messages"]
    assert len(messages) == api.WEB_HISTORY_LIMIT and messages[-1]["text"] == f"m{api.WEB_HISTORY_LIMIT + 4}"


async def test_waiting_lists_each_item_with_its_buttons(endpoint):
    endpoint.waiting = [open_items.Waiting("abcd1234", "send_email", "Email to asha@x.test", "An email to asha@x.test",
                                           [open_items.button("abcd1234", open_items.RESUME, "Finish it")])]
    assert await api.web_waiting(endpoint.user.id) == {"items": [{
        "ref": "abcd1234", "kind": "send_email", "title": "Email to asha@x.test", "text": "An email to asha@x.test",
        "buttons": [{"id": "oi:abcd1234:resume", "title": "Finish it"}]}]}


def test_the_web_endpoints_need_the_service_token():
    paths = {route.path for route in api.router.routes}
    assert {"/internal/web/messages", "/internal/web/messages/{user_id}", "/internal/web/waiting/{user_id}"} <= paths
    assert any(getattr(d.dependency, "__name__", "") == "require_service_token" for d in api.router.dependencies)


# --- open_items.waiting_list --------------------------------------------------------

def _item(kind, **payload):
    return SimpleNamespace(id=uuid.uuid4(), kind=kind, payload={"to": "asha@x.test", **payload},
                           created_at=datetime.now(UTC), expires_at=datetime.now(UTC) + timedelta(hours=1))


async def test_waiting_list_leaves_out_wi_own_questions_undo_and_queued_emails(monkeypatch):
    email, pick, queued = _item("send_email"), _item(open_items.pending.REPLY_PICK_KIND), _item("send_email", send_at="x")

    async def live(user_id):
        return [email, pick, queued]

    monkeypatch.setattr(open_items, "_live", live)
    [row] = await open_items.waiting_list(uuid.uuid4())
    ref = open_items.pending.ref(email)
    assert (row.ref, row.kind, row.title) == (ref, "send_email", "Email to asha@x.test")
    assert [b["id"] for b in row.buttons] == [f"oi:{ref}:resume", f"oi:{ref}:drop"]


# --- the expert follows get_answer's research decision --------------------------------

async def test_a_turn_records_get_answers_last_decision_and_its_complete_question(monkeypatch):
    """_run_agent (both channels): what get_answer decided while the agent ran
    reaches the outcome; no decision (a greeting, a task, a clarifying
    question still open) means no expert."""
    from wi_super_root.agent.answers.criticality import gate

    said: list[tuple[bool, str]] = []

    async def agent(user_id, from_number, body, **_kwargs):
        for deep, question in said:
            gate.decided(deep, question)
        return AgentReply([OutboundMessage("answer")])

    monkeypatch.setattr(turns, "ainvoke_agent", agent)
    flags = SimpleNamespace(criticality_mode_for=lambda phone: "off")
    user = _user()

    outcome = turns._Outcome()
    await turns._run_agent(turns._Turn(PHONE, "hi", turns._not_sent), user, flags, outcome)
    assert (outcome.researched, outcome.question) == (False, "")

    said[:] = [(False, "draft"), (True, "my lower back hurts after sitting; 3 weeks")]
    outcome = turns._Outcome()
    await turns._run_agent(turns._Turn(PHONE, "3 weeks", turns._not_sent), user, flags, outcome)
    assert (outcome.researched, outcome.question) == (True, "my lower back hurts after sitting; 3 weeks")


async def test_the_web_reply_carries_the_decision_only_when_the_turn_succeeded(web, monkeypatch):
    async def researched(turn, user, flags, outcome):
        outcome.agent_reply = AgentReply([OutboundMessage("answer")])
        outcome.researched, outcome.question = True, "the complete question"

    monkeypatch.setattr(turns, "_run_agent", researched)
    reply = await turns.answer_on_web(_user(), "3 weeks")
    assert (reply.researched, reply.question) == (True, "the complete question")

    web.error = RuntimeError("down")

    async def broken(turn, user, flags, outcome):
        outcome.researched = True
        raise RuntimeError("down")

    monkeypatch.setattr(turns, "_run_agent", broken)
    assert (await turns.answer_on_web(_user(), "x")).researched is False


async def test_a_researched_reply_says_its_answer_as_the_history_keeps_it(endpoint, monkeypatch):
    """The web keeps the expert card under this text, so it is still there after a reload."""
    from langchain_core.messages import AIMessage, HumanMessage

    async def researched(user, text, chat_id=None):
        reply = AgentReply([OutboundMessage("The long answer"), OutboundMessage("score 0.8")])
        reply.researched, reply.question = True, "q"
        return reply

    monkeypatch.setattr(api, "answer_on_web", researched)
    endpoint.thread = [HumanMessage("q"), AIMessage("The long answer")]
    out = await api.web_message(api.WebMessageRequest(user_id=str(endpoint.user.id), text="q"))
    assert out["answer"] == "The long answer" and out["recommend_expert"] is True


async def test_the_no_expert_note_is_kept_in_that_web_chat(endpoint, monkeypatch):
    """Live 2026-12-15: the "stay tuned" note vanished on a reload; it is now Wi's message in the chat."""
    from wi_common.security.gate import NO_EXPERT_YET
    from wi_super_root.agent.memory.chat import threads

    chat = SimpleNamespace(id=uuid.uuid4(), user_id=endpoint.user.id, channel="web")
    endpoint.chats[chat.id] = chat
    kept = []

    async def record(user_id, from_number, text):
        kept.append((threads.thread_id_for(user_id), text))

    monkeypatch.setattr(api, "record_assistant_message", record)
    out = await api.web_no_expert(api.WebNoExpertRequest(user_id=endpoint.user.id, chat_id=chat.id))
    assert out == {"saved": True}
    assert kept == [(threads.web_thread(chat.id), NO_EXPERT_YET)]


async def test_no_note_goes_into_someone_elses_chat(endpoint, monkeypatch):
    chat = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), channel="web")
    endpoint.chats[chat.id] = chat
    kept = []

    async def record(user_id, from_number, text):
        kept.append(text)

    monkeypatch.setattr(api, "record_assistant_message", record)
    with pytest.raises(HTTPException) as refused:
        await api.web_no_expert(api.WebNoExpertRequest(user_id=endpoint.user.id, chat_id=chat.id))
    assert refused.value.status_code == 404 and kept == []


async def test_after_google_connects_the_web_request_waiting_for_it_runs_again_in_that_chat(endpoint):
    """Live 2026-12-16: "send gmail to ..." on the website got the connect
    prompt; after connecting, nothing ran (the replay was WhatsApp-only)."""
    from langchain_core.messages import ToolMessage

    chat = await _a_chat(endpoint)
    endpoint.asked.clear()
    endpoint.thread = [HumanMessage("send gmail to a@b.test"), AIMessage(""),
                       ToolMessage("Connect Google", tool_call_id="c1", name="draft_send_email",
                                   artifact={"kind": api.CONNECT_ARTIFACT_KIND, "text": "Connect Google"})]
    reply = await api.web_replay(api.WebReplayRequest(user_id=endpoint.user.id))
    assert endpoint.asked == ["send gmail to a@b.test"] and endpoint.answered_in == chat
    assert reply["replayed"] is True and reply["question"] == "send gmail to a@b.test"
    assert [m["text"] for m in reply["messages"]] == ["Sure", "More"]
    assert endpoint.threads_read[-1] == f"web-{chat}"


async def test_an_answered_web_question_is_never_run_again(endpoint):
    await _a_chat(endpoint)
    endpoint.asked.clear()
    endpoint.thread = [HumanMessage("what's the weather"), AIMessage("Sunny")]
    assert await api.web_replay(api.WebReplayRequest(user_id=endpoint.user.id)) == {"messages": [], "replayed": False}
    assert endpoint.asked == []
