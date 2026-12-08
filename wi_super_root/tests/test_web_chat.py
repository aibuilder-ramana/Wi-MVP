"""The Wi agent's chat inside the app (web_chat.py, agent/channel.py):

- a turn from the app sends NOTHING on WhatsApp - not the reply, and not what
  a turn otherwise sends by itself (the Google connect button, the LinkedIn
  template, the "Sent the email" notice); the Meta clients are faked at the
  edge and must see zero calls;
- it takes the very same turn lock as a WhatsApp turn (same key: the digits)
  and gives up with agent_busy instead of running beside one;
- the history shows what WhatsApp showed: the same rule as reply_from_result;
- tapped buttons are routed as the webhook routes them.
"""
import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from wi_meta import Sent
from wi_nudges.schemas import ButtonSpec, NudgeReply, NudgeStatus
from wi_super_root import internal_api, web_chat
from wi_super_root.agent import channel as agent_channel
from wi_super_root.agent import graph
from wi_super_root.agent.answers import plan as answer_buttons
from wi_super_root.agent.connections import google, linkedin
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.waiting import undo_send
from wi_super_root.onboarding import WELCOME_BUTTON_QUERIES
from wi_super_root.whatsapp import send as whatsapp_send
from wi_super_root.whatsapp import turns
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

PHONE = "+1 (415) 555-0100"
DIGITS = "14155550100"


class RecordingMeta:
    """Stands in for every Meta client: records any send, of any kind."""

    def __init__(self, result=None):
        self.calls = []
        self.result = result

    def __getattr__(self, name):
        def send(*args, **kwargs):
            self.calls.append(name)
            return self.result
        return send


@pytest.fixture
def meta(monkeypatch):
    """Every way wi_super_root reaches WhatsApp, faked and counted."""
    clients = SimpleNamespace(
        send=RecordingMeta("wamid.x"), google=RecordingMeta("wamid.g"), linkedin=RecordingMeta(Sent("wamid.l")),
    )
    monkeypatch.setattr(whatsapp_send, "_client", clients.send)
    monkeypatch.setattr(google, "_whatsapp_client", clients.google)
    monkeypatch.setattr(linkedin, "_whatsapp_client", clients.linkedin)
    clients.total = lambda: len(clients.send.calls) + len(clients.google.calls) + len(clients.linkedin.calls)
    return clients


def _user(phone=PHONE):
    return SimpleNamespace(id=uuid.uuid4(), phone_number=phone)


def _fake_db(monkeypatch, module, user):
    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, model, key):
            return user if user is not None and key == user.id else None

    monkeypatch.setattr(module.db_manager, "session", lambda: Session())


# ---------------------------------------------------------------- the channel

async def _run_tools(tools, calls):
    """The tool calls run by LangGraph itself (a ToolNode in a compiled graph);
    the ToolMessages back."""
    builder = StateGraph(MessagesState)
    builder.add_node("tools", ToolNode(tools))
    builder.add_edge(START, "tools")
    builder.add_edge("tools", END)
    result = await builder.compile().ainvoke({"messages": [AIMessage("", tool_calls=calls)]})
    return [m for m in result["messages"] if isinstance(m, ToolMessage)]


def test_the_channel_is_whatsapp_unless_a_turn_says_otherwise():
    assert agent_channel.current() == agent_channel.WHATSAPP and not agent_channel.is_web()
    with agent_channel.using(agent_channel.WEB):
        assert agent_channel.is_web()
    assert agent_channel.current() == agent_channel.WHATSAPP
    with pytest.raises(ValueError), agent_channel.using("sms"):
        pass


async def test_the_channel_reaches_the_tools_langgraph_runs():
    """LangGraph runs tools in tasks of their own: they still see the channel
    of the turn that started them (contextvars are copied into tasks)."""
    @tool
    async def which_channel() -> str:
        """Returns the channel."""
        return agent_channel.current()

    calls = [{"id": "c1", "name": "which_channel", "args": {}}]
    with agent_channel.using(agent_channel.WEB):
        [result] = await _run_tools([which_channel], calls)
    assert result.content == "web"
    [result] = await _run_tools([which_channel], calls)
    assert result.content == "whatsapp"


@pytest.fixture
def agent_turn(monkeypatch):
    """ainvoke_agent for real, with the graph and the routing faked: its
    _carry_out runs the given tools through a real ToolNode."""
    seen = SimpleNamespace(config=None, tools=[])

    async def repair(graph_, user_id):
        return None

    async def route(graph_, user_id, question):
        return None, []

    async def for_decision(decision, items, user_id, config, question):
        return SimpleNamespace(more=[], words=None, rest="")

    async def carry_out(graph_, config, plans, said, rest, open_items_on):
        seen.config = config
        calls = [{"id": f"c{i}", "name": t.name, "args": {}} for i, t in enumerate(seen.tools)]
        results = await _run_tools(seen.tools, calls)
        return graph.reply_from_result({"messages": [HumanMessage(said), AIMessage("", tool_calls=calls),
                                                     *results, AIMessage("model words")]})

    monkeypatch.setattr(graph, "get_agent_graph", lambda include_reminders=False: object())
    monkeypatch.setattr(graph, "_repair", repair)
    monkeypatch.setattr(graph, "_route", route)
    monkeypatch.setattr(graph.reply_handle, "for_decision", for_decision)
    monkeypatch.setattr(graph, "_carry_out", carry_out)
    return seen


def _connect_tools(user_id):
    @tool(response_format="content_and_artifact")
    async def needs_google() -> tuple[str, dict]:
        """A Google tool finding no connection."""
        return await google.not_connected_message(user_id, None)

    @tool(response_format="content_and_artifact")
    async def needs_linkedin() -> tuple[str, dict]:
        """career_context finding nothing stored."""
        sent = await linkedin.send_linkedin_connect_prompt(user_id)
        text = sent if sent is not None else linkedin.linkedin_connect_fallback_text()
        return text, {"kind": "linkedin_connect_prompt", "text": text}

    return [needs_google, needs_linkedin]


async def test_a_web_turn_sends_neither_the_google_button_nor_the_linkedin_template(monkeypatch, meta, agent_turn):
    user = _user()
    _fake_db(monkeypatch, google, user)
    _fake_db(monkeypatch, linkedin, user)
    agent_turn.tools = _connect_tools(user.id)
    reply = await graph.ainvoke_agent(user.id, DIGITS, "read my email", channel=agent_channel.WEB)
    assert meta.total() == 0
    assert agent_turn.config["configurable"]["channel"] == "web"
    # What the app gets instead: the link and the LinkedIn steps, in the reply.
    assert "/connect/whatsapp#" in reply.messages[0].text
    assert reply.messages[1].text == linkedin.linkedin_connect_fallback_text()
    assert agent_channel.current() == agent_channel.WHATSAPP   # reset after the turn


async def test_a_whatsapp_turn_still_sends_both(monkeypatch, meta, agent_turn):
    """The same turn from WhatsApp (the default): unchanged - the button and
    the template go out, and the reply says nothing on top of them."""
    user = _user()
    _fake_db(monkeypatch, google, user)
    _fake_db(monkeypatch, linkedin, user)
    agent_turn.tools = _connect_tools(user.id)
    reply = await graph.ainvoke_agent(user.id, DIGITS, "read my email")
    assert meta.google.calls == ["send_cta_url_button"] and meta.linkedin.calls == ["send_template"]
    assert agent_turn.config["configurable"]["channel"] == "whatsapp"
    assert reply.messages == []


# ---------------------------------------------------------------- "Sent the email" after the undo window

async def test_an_email_confirmed_in_the_app_is_queued_as_web(monkeypatch):
    monkeypatch.setattr(undo_send, "_schedule", lambda action_id, seconds: None)
    action = SimpleNamespace(id=uuid.uuid4(), payload={"to": "a@b.test"}, expires_at=datetime.now(UTC),
                             user_id=uuid.uuid4(), created_at=datetime.now(UTC))
    monkeypatch.setattr(undo_send.pending, "ref", lambda a: "0123abcd")
    with agent_channel.using(agent_channel.WEB):
        await undo_send.queue(action, DIGITS)
    assert action.payload["channel"] == "web"
    whatsapp = SimpleNamespace(id=uuid.uuid4(), payload={"to": "a@b.test"}, expires_at=datetime.now(UTC))
    await undo_send.queue(whatsapp, DIGITS)
    assert "channel" not in whatsapp.payload        # a WhatsApp turn: the payload as before


async def test_the_sent_notice_of_an_app_email_goes_into_the_chat_only(monkeypatch, meta):
    recorded = []

    async def record(user_id, from_number, text):
        recorded.append(text)

    monkeypatch.setattr(graph, "record_assistant_message", record)
    await undo_send._tell_in_app(uuid.uuid4(), DIGITS, "Sent the email to a@b.test.")
    assert recorded == ["Sent the email to a@b.test."] and meta.total() == 0


async def test_send_due_tells_by_the_channel_the_email_was_confirmed_on(monkeypatch):
    """send_due picks the notice by the payload's channel; the queue/send
    itself is tested against Postgres in test_undo_send_db.py."""
    told = []

    async def tell(user_id, from_number, text):
        told.append(("whatsapp", text))

    async def tell_in_app(user_id, from_number, text):
        told.append(("app", text))

    async def send_email(action, session, user_id):
        return "Sent the email to a@b.test.", None

    rows = {}

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, model, key):
            return rows[key]

    async def claim(session, action):
        return action

    from wi_super_root.agent.waiting import drafts
    monkeypatch.setattr(drafts, "_executors", lambda: {"send_email": send_email})
    monkeypatch.setattr(undo_send, "_tell", tell)
    monkeypatch.setattr(undo_send, "_tell_in_app", tell_in_app)
    monkeypatch.setattr(undo_send.db_manager, "session", lambda: Session())
    monkeypatch.setattr(undo_send.pending, "claim", claim)
    past = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    for channel in (None, "web"):
        payload = {"send_at": past, "from_number": DIGITS} | ({"channel": channel} if channel else {})
        action = SimpleNamespace(id=uuid.uuid4(), kind="send_email", payload=payload, user_id=uuid.uuid4())
        rows[action.id] = action
        await undo_send.send_due(action.id)
    assert told == [("whatsapp", "Sent the email to a@b.test."), ("app", "Sent the email to a@b.test.")]


# ---------------------------------------------------------------- the turn lock

async def test_an_app_turn_waits_for_a_whatsapp_turn_and_gives_up_busy():
    """Same key as the webhook (Meta's `from`: digits): while a WhatsApp turn
    runs, the app's turn is refused after its wait; once it ends, it runs."""
    started, finish = asyncio.Event(), asyncio.Event()

    async def whatsapp_turn():
        async with turns._one_turn_at_a_time(DIGITS):
            started.set()
            await finish.wait()

    task = asyncio.create_task(whatsapp_turn())
    await started.wait()
    with pytest.raises(turns.TurnBusy):
        async with turns.one_turn_or_busy(DIGITS, 0.05):
            pytest.fail("ran beside the WhatsApp turn")
    async with turns.one_turn_or_busy("14155550199", 0.05):   # someone else: not blocked
        pass
    finish.set()
    await task
    ran = False
    async with turns.one_turn_or_busy(DIGITS, 0.05):
        ran = True
    assert ran and DIGITS not in turns._turn_locks and DIGITS not in turns._turn_waiters


async def test_a_whatsapp_turn_waits_for_an_app_turn():
    order = []
    inside = asyncio.Event()

    async def app_turn():
        async with turns.one_turn_or_busy(DIGITS, 1.0):
            inside.set()
            await asyncio.sleep(0.05)
            order.append("app")

    task = asyncio.create_task(app_turn())
    await inside.wait()
    async with turns._one_turn_at_a_time(DIGITS):
        order.append("whatsapp")
    await task
    assert order == ["app", "whatsapp"]


async def test_the_app_turn_is_busy_when_another_process_holds_the_lock(monkeypatch):
    from wi_super_root.whatsapp import turn_lock

    @contextlib.asynccontextmanager
    async def held_elsewhere(from_number, wait_seconds):
        yield False

    monkeypatch.setattr(turn_lock, "across_processes", held_elsewhere)
    with pytest.raises(turns.TurnBusy):
        async with turns.one_turn_or_busy(DIGITS, 0.05):
            pytest.fail("ran without the lock")
    assert DIGITS not in turns._turn_locks


# ---------------------------------------------------------------- the history

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def _human(text, at=T0):
    return HumanMessage(text, id=thread_messages.stamped_id(at))


def _said(at=T0, text="Done - noted."):
    return AIMessage(text, id=thread_messages.stamped_id(at))


def _call(name="get_answer", call_id="t1"):
    return AIMessage("", id=f"lc_run-{call_id}", tool_calls=[{"id": call_id, "name": name, "args": {}}])


def _result(artifact=None, content="raw tool output: inbox of a@b.test", call_id="t1", name="get_answer"):
    return ToolMessage(content, tool_call_id=call_id, name=name, artifact=artifact, id=f"tm-{call_id}")


def _texts(messages):
    return [(m.role, m.text_md) for m in messages]


def test_a_typed_question_and_the_models_answer():
    thread = [_human("[Criticality: low] What's on tomorrow?"), _call("calendar"), _result(name="calendar"),
              AIMessage("You have **2 meetings** 🙂", id="lc_run-final")]
    messages, summarized = web_chat.normalize(thread)
    assert _texts(messages) == [("user", "What's on tomorrow?"), ("wi", "You have **2 meetings**")]
    user, wi = messages
    assert (user.at, user.at_exact, user.source) == (T0, True, "typed")
    assert (wi.id, wi.at, wi.at_exact) == ("lc_run-final", T0, False)   # the model's reply: the question's time
    assert not summarized


def test_a_verbatim_reply_is_shown_with_its_buttons_and_follow_up_and_the_model_text_is_not():
    artifact = {"kind": "answer", "text": "Here is the plan.", "buttons": [],
                "follow_up": {"text": answer_buttons.OFFER_TEXT,
                              "buttons": [answer_buttons.MAKE_PLAN, answer_buttons.NO_PLAN]}}
    thread = [_human("Help me prepare"), _call(), _result(artifact), AIMessage("my own words", id="lc_run-x")]
    messages, _ = web_chat.normalize(thread)
    assert _texts(messages) == [("user", "Help me prepare"), ("wi", "Here is the plan."), ("wi", answer_buttons.OFFER_TEXT)]
    assert [m.id for m in messages[1:]] == ["tm-t1:0", "tm-t1:1"]
    assert [b.model_dump() for b in messages[2].buttons] == [answer_buttons.MAKE_PLAN, answer_buttons.NO_PLAN]
    # The same thing WhatsApp was sent.
    sent = graph.reply_from_result({"messages": thread})
    assert [m.text for m in sent.messages] == [m.text_md for m in messages[1:]]


def test_a_tool_result_and_wis_notes_never_show():
    thread = [_human("[details they gave: x] find emails"), _call("search_emails"),
              _result(content="From: a@b.test Subject: salary", name="search_emails"), AIMessage("Found 1.", id="lc_run-y")]
    messages, _ = web_chat.normalize(thread)
    assert all("a@b.test" not in m.text_md and "details" not in m.text_md for m in messages)


def test_the_connect_button_and_the_linkedin_template_show_as_what_whatsapp_got():
    thread = [_human("read my mail"), _call("get_recent_emails"),
              _result({"kind": google.CONNECT_ARTIFACT_KIND, "text": ""}, name="get_recent_emails"),
              _human("my career?", T0 + timedelta(minutes=1)), _call("career_context", "t2"),
              _result({"kind": "linkedin_connect_prompt", "text": ""}, call_id="t2", name="career_context")]
    messages, _ = web_chat.normalize(thread)
    assert _texts(messages)[1] == ("wi", google.CONNECT_BUTTON_BODY)
    assert [c.model_dump() for c in messages[1].cards] == [{"type": "action", "action": "connect_google",
                                                            "title": "Connect Google"}]
    assert _texts(messages)[3] == ("wi", linkedin.linkedin_connect_fallback_text())


def test_the_connect_text_fallback_shows_without_its_link():
    """A turn from the app gets the text fallback with a signed link; the app
    shows the card instead, and never the link."""
    text = "You haven't connected your Google account yet - connect here: https://wi.test/connect/whatsapp#tok"
    thread = [_human("read my mail"), _call("get_recent_emails"),
              _result({"kind": google.CONNECT_ARTIFACT_KIND, "text": text}, name="get_recent_emails"),
              AIMessage(text, id="lc_run-z")]
    messages, _ = web_chat.normalize(thread)
    assert _texts(messages) == [("user", "read my mail"), ("wi", google.CONNECT_BUTTON_BODY)]
    assert [c.action for c in messages[1].cards] == ["connect_google"]
    assert all("#tok" not in m.text_md for m in messages)


def test_replies_written_in_code_show_once():
    """_carry_out's code replies and record_assistant_message (stamped) show;
    the copy _answer_in_code writes after its get_answer artifact does not."""
    artifact = {"kind": "answer", "text": "Kerala, 4 days: ...", "buttons": []}
    thread = [_human("Kerala, 4 days"), AIMessage("", id="x1", tool_calls=[{"id": "code_1", "name": "get_answer", "args": {}}]),
              _result(artifact, call_id="code_1"), _said(text="Kerala, 4 days: ..."),
              _said(T0 + timedelta(minutes=5), "Sent the email to a@b.test.")]
    messages, _ = web_chat.normalize(thread)
    assert _texts(messages) == [("user", "Kerala, 4 days"), ("wi", "Kerala, 4 days: ..."),
                                ("wi", "Sent the email to a@b.test.")]
    assert messages[2].at_exact and messages[2].at == T0 + timedelta(minutes=5)


def test_a_scheduled_task_shows_only_wis_answer_and_the_summary_is_flagged():
    thread = [SystemMessage("Summary...", id=thread_messages.SUMMARY_MESSAGE_ID),
              _human(f"{internal_api.SCHEDULED_TASK_NOTE} check my inbox"), AIMessage("Nothing urgent.", id="lc_run-z")]
    messages, summarized = web_chat.normalize(thread)
    assert _texts(messages) == [("wi", "Nothing urgent.")] and messages[0].source == "scheduled"
    assert summarized


def test_a_legacy_button_shows_its_title_and_out_of_steps_its_message():
    thread = [_human(answer_buttons.TAP_MESSAGES["plan:make"]), AIMessage(graph._LANGGRAPH_OUT_OF_STEPS, id="lc_run-o")]
    messages, _ = web_chat.normalize(thread)
    assert _texts(messages) == [("user", "Make it a plan"), ("wi", graph.OUT_OF_STEPS_MESSAGE)]
    assert messages[0].source == "tap"


def test_paging_back_by_id():
    thread = []
    for i in range(5):
        thread += [_human(f"q{i}", T0 + timedelta(minutes=i)), AIMessage(f"a{i}", id=f"lc_run-{i}")]
    messages, _ = web_chat.normalize(thread)
    newest, more = web_chat.page(messages, None, 4)
    assert [m.text_md for m in newest] == ["q3", "a3", "q4", "a4"] and more
    older, more = web_chat.page(messages, newest[0].id, 4)
    assert [m.text_md for m in older] == ["q1", "a1", "q2", "a2"] and more
    assert web_chat.page(messages, "gone", 4) == ([], False)


# ---------------------------------------------------------------- taps

def test_buttons_are_routed_as_the_webhook_routes_them():
    assert web_chat.tap_question("oi:0123abcd:y") == "oi:0123abcd:y"
    for payload, words in answer_buttons.TAP_MESSAGES.items():
        assert web_chat.tap_question(payload) == words
    for payload, words in WELCOME_BUTTON_QUERIES.items():
        assert web_chat.tap_question(payload) == words
    assert web_chat.tap_question("something:else") is None


# ---------------------------------------------------------------- POST /internal/agent/message

@pytest.fixture
def turn(monkeypatch, meta):
    """A user, their thread in memory, and ainvoke_agent replaced by a fake
    that writes the turn to that thread (as the real one does)."""
    from wi_common.config import get_settings
    monkeypatch.setattr(get_settings().feature_flags, "langgraph_agent_enabled", True)
    world = SimpleNamespace(user=_user(), thread=[], calls=[], reply=None, delay=0.0, error=None)
    _fake_db(monkeypatch, web_chat, world.user)

    async def load(user_id):
        return list(world.thread)

    async def ainvoke(user_id, from_number, question, inbound_message_id=None, channel="whatsapp"):
        world.calls.append((user_id, from_number, question, inbound_message_id, channel))
        await asyncio.sleep(world.delay)
        if world.error:
            raise world.error
        world.thread += [_human(question, datetime.now(UTC)), AIMessage(f"answer to {question}", id=f"lc_run-{len(world.thread)}")]
        return world.reply or AgentReply.from_text(f"answer to {question}")

    monkeypatch.setattr(web_chat, "_load_thread", load)
    monkeypatch.setattr(web_chat, "ainvoke_agent", ainvoke)
    return world


def _body(world, **fields):
    return web_chat.MessageIn(user_id=world.user.id, client_id="c-1", **fields)


async def test_a_typed_message_is_answered_in_the_response_and_nothing_goes_to_whatsapp(turn, meta):
    out = await web_chat.message(_body(turn, text="  What's on tomorrow?  "))
    assert turn.calls == [(turn.user.id, DIGITS, "What's on tomorrow?", "web:c-1", "web")]
    assert out.status == "ok"
    assert (out.user_message.role, out.user_message.text_md) == ("user", "What's on tomorrow?")
    assert _texts(out.messages) == [("wi", "answer to What's on tomorrow?")]
    # The same ids the history gives.
    history = await web_chat.history(turn.user.id, None, 50)
    assert [m.id for m in history.messages] == [out.user_message.id, out.messages[0].id]
    assert meta.total() == 0


async def test_what_the_thread_does_not_keep_comes_back_ephemeral(turn):
    turn.reply = AgentReply([OutboundMessage("answer to hi"),
                             OutboundMessage("Want to finish it?", [{"id": "oi:0123abcd:resume", "title": "Finish it"}])])
    out = await web_chat.message(_body(turn, text="hi"))
    assert _texts(out.messages) == [("wi", "answer to hi"), ("wi", "Want to finish it?")]
    offer = out.messages[1]
    assert offer.ephemeral and offer.id.startswith("eph:") and offer.buttons[0].id == "oi:0123abcd:resume"


async def test_a_tapped_button_is_sent_as_the_webhook_sends_it(turn):
    await web_chat.message(_body(turn, button_id="plan:make"))
    await web_chat.message(_body(turn, button_id="oi:0123abcd:y"))
    assert [c[2] for c in turn.calls] == [answer_buttons.TAP_MESSAGES["plan:make"], "oi:0123abcd:y"]


@pytest.mark.parametrize("fields", [{}, {"text": "  "}, {"text": "x", "button_id": "plan:make"}, {"text": "x" * 4001}])
async def test_exactly_one_of_text_or_button(turn, fields):
    with pytest.raises(HTTPException) as err:
        await web_chat.message(_body(turn, **fields))
    assert (err.value.status_code, err.value.detail) == (422, {"code": "validation"}) and turn.calls == []


async def test_an_unknown_button_is_refused(turn):
    with pytest.raises(HTTPException) as err:
        await web_chat.message(_body(turn, button_id="nudge:done:abc"))   # plumbing off: not routed, as on WhatsApp
    assert (err.value.status_code, err.value.detail) == (422, {"code": "unknown_button"})


async def test_an_unknown_user_is_a_404(turn):
    with pytest.raises(HTTPException) as err:
        await web_chat.message(web_chat.MessageIn(user_id=uuid.uuid4(), client_id="c", text="hi"))
    assert (err.value.status_code, err.value.detail) == (404, {"code": "user_not_found"})


async def test_a_number_the_agent_is_not_on_for_is_refused(turn, monkeypatch):
    from wi_common.config import get_settings
    monkeypatch.setattr(get_settings().feature_flags, "langgraph_agent_enabled", False)
    with pytest.raises(HTTPException) as err:
        await web_chat.message(_body(turn, text="hi"))
    assert (err.value.status_code, err.value.detail) == (403, {"code": "agent_not_enabled"})


async def test_busy_while_a_whatsapp_turn_runs(turn, monkeypatch, meta):
    monkeypatch.setattr(web_chat, "LOCK_WAIT_SECONDS", 0.05)
    started, finish = asyncio.Event(), asyncio.Event()

    async def whatsapp_turn():
        async with turns._one_turn_at_a_time(DIGITS):     # the webhook's key: Meta's `from`
            started.set()
            await finish.wait()

    task = asyncio.create_task(whatsapp_turn())
    await started.wait()
    with pytest.raises(HTTPException) as err:
        await web_chat.message(_body(turn, text="hi"))
    finish.set()
    await task
    assert (err.value.status_code, err.value.detail) == (409, {"code": "agent_busy"})
    assert turn.calls == [] and meta.total() == 0


async def test_a_user_without_a_number_gets_a_lock_of_their_own(turn):
    turn.user.phone_number = None
    out = await web_chat.message(_body(turn, text="hi"))
    assert out.status == "ok" and turn.calls[0][1] == ""


async def test_a_turn_too_slow_or_failing_gets_whatsapps_apology_once(turn, monkeypatch, meta):
    from wi_super_root.config import get_settings
    monkeypatch.setattr(get_settings().agent, "turn_timeout_seconds", 0.05)
    turn.delay = 1.0
    out = await web_chat.message(_body(turn, text="slow"))
    assert out.status == "timeout" and _texts(out.messages) == [("wi", turns.TOO_SLOW_MESSAGE)]
    assert out.messages[0].ephemeral and out.user_message.id == "web:c-1"
    turn.delay, turn.error = 0.0, RuntimeError("boom")
    out = await web_chat.message(_body(turn, text="broken"))
    assert out.status == "failed" and _texts(out.messages) == [("wi", turns.SOMETHING_WENT_WRONG)]
    assert meta.total() == 0


async def test_a_reminder_button_goes_to_wi_nudges_and_its_reply_to_the_chat(turn, monkeypatch, meta):
    from wi_common.config import get_settings
    monkeypatch.setattr(get_settings().feature_flags, "nudges_plumbing_enabled", True)
    taps, recorded = [], []

    async def handle_tap(user_id, from_number, payload, wamid, llm_complete=None):
        taps.append((from_number, payload, wamid))
        return NudgeReply(status=NudgeStatus.COMPLETED, text="Snoozed for an hour.",
                          buttons=[ButtonSpec(id="nudge:undo:abc", title="Undo")])

    async def record(user_id, from_number, text):
        recorded.append(text)
        turn.thread.append(_said(datetime.now(UTC), text))

    monkeypatch.setattr(web_chat.nudges_service, "handle_tap", handle_tap)
    monkeypatch.setattr(web_chat, "record_assistant_message", record)
    out = await web_chat.message(_body(turn, button_id="nudge:snzto:abc:1h", button_title="In 1 hour"))
    assert taps == [(DIGITS, "nudge:snzto:abc:1h", "web:c-1")] and recorded == ["Snoozed for an hour."]
    assert turn.calls == []                               # the model never sees it
    assert (out.user_message.text_md, out.user_message.ephemeral) == ("In 1 hour", True)
    [reply] = out.messages
    assert reply.text_md == "Snoozed for an hour." and not reply.ephemeral
    assert reply.buttons[0].id == "nudge:undo:abc"       # live buttons, even though the thread keeps only text
    assert meta.total() == 0


# ---------------------------------------------------------------- HTTP

@pytest.fixture
def http(monkeypatch):
    from wi_common.config import get_settings

    monkeypatch.setattr(get_settings().security, "internal_service_token", "test-service-token")
    app = FastAPI()
    app.include_router(internal_api.router)
    return TestClient(app), {"X-Service-Token": "test-service-token"}


def test_the_agent_routes_need_the_service_token(http):
    client, _ = http
    assert client.get(f"/internal/agent/history/{uuid.uuid4()}").status_code == 401
    assert client.post("/internal/agent/message", json={}).status_code == 401


def test_history_over_http(http, turn):
    client, headers = http
    turn.thread = [_human("hi"), AIMessage("hello", id="lc_run-1")]
    response = client.get(f"/internal/agent/history/{turn.user.id}?limit=1", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert [m["text_md"] for m in body["messages"]] == ["hello"] and body["has_more"]
    assert body["next_before"] == "lc_run-1" and body["older_summarized"] is False
    assert client.get(f"/internal/agent/history/{uuid.uuid4()}", headers=headers).json() == {
        "detail": {"code": "user_not_found"}}
    assert client.get(f"/internal/agent/history/{turn.user.id}?limit=500", headers=headers).status_code == 422
