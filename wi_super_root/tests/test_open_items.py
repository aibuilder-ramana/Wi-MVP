"""Open items (agent/tools/approvals/open_items.py): every question Wi is
waiting on is one item; buttons carry the item's id so a tap goes exactly
to its question; a newer question parks the older one, and Wi offers once
to finish it with [Finish it] [Drop it] buttons.

Live 2026-12-04: "Just suggest" on interview questions was taken as the
content of an email that was waiting. All on a fake store - no database,
no model calls."""
import itertools
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_common.db.models import PendingActionStatus
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.tools.answers.clarify import in_answer
from wi_super_root.agent.tools.answers.steps import step02_clarify
from wi_super_root.agent.tools.approvals import awaiting, confirm, open_items, pending
from wi_super_root.config import get_settings

# The real functions - conftest stubs them for every other test.
REAL = {name: getattr(open_items, name) for name in ("open_item", "park_older", "resume_offer")}
USER = uuid.uuid4()
_clock = itertools.count()


class Store:
    def __init__(self):
        self.rows = []

    def live(self):
        rows = [r for r in self.rows if r.status == PendingActionStatus.PENDING]
        return sorted(rows, key=lambda r: r.created_at, reverse=True)

    def add(self, kind, payload):
        row = SimpleNamespace(id=uuid.uuid4(), kind=kind, payload=payload, status=PendingActionStatus.PENDING,
                              created_at=next(_clock))
        self.rows.append(row)
        return row


@pytest.fixture
def store(monkeypatch):
    s = Store()

    @asynccontextmanager
    async def session():
        yield SimpleNamespace(commit=_noop)

    async def live_items(session, user_id):
        return s.live()

    async def create_pending_action(user_id, kind, payload, ttl):
        row = s.add(kind, payload)
        row.ttl = ttl
        return row

    monkeypatch.setattr(open_items, "db_manager", SimpleNamespace(session=session))
    monkeypatch.setattr(pending, "live_items", live_items)
    monkeypatch.setattr(pending, "create_pending_action", create_pending_action)
    monkeypatch.setattr(awaiting, "create_pending_action", create_pending_action)
    for name, fn in REAL.items():
        monkeypatch.setattr(open_items, name, fn)
    return s


async def _noop():
    return None


def _clarify(store, request="i want to prepare for lld"):
    return store.add(pending.CLARIFY_KIND, {"topic": "career", "question": "1. Which role?\n2. When?",
                                            "request": request})


# --- the ids on the buttons --------------------------------------------------------

def test_a_button_carries_its_items_id_and_comes_back_parsed():
    tap = open_items.button("0123abcd", pending.JUST_SUGGEST_ANSWER, "Just suggest")
    assert tap == {"id": "oi:0123abcd:s", "title": "Just suggest"}
    assert open_items.parse_tap(tap["id"]) == ("0123abcd", "s")
    assert open_items.parse_tap("oi:0123abcd:resume") == ("0123abcd", "resume")
    for typed in ("Just suggest", "oi:XYZ:s", "oi:0123abcd:", "say oi:0123abcd:s", "plan:make"):
        assert open_items.parse_tap(typed) is None                  # only an exact id is a tap


def test_ids_fit_whatsapp_button_limits():
    tap = open_items.button("0123abcd", open_items.RESUME, "Finish it")
    assert len(tap["id"]) <= 256 and len(tap["title"]) <= 20


# --- a newer question parks the older one --------------------------------------------

async def test_a_new_question_parks_the_older_question_but_never_a_draft(store):
    older = _clarify(store)
    draft = store.add("send_email", {"to": "a@example.test"})
    ref = await open_items.open_item(USER, pending.AWAITING_KIND, {"action": "the email", "question": "What should it say?"})
    newest = store.live()[0]
    assert pending.ref(newest) == ref and not newest.payload.get("parked")
    assert older.payload["parked"] is True
    assert "parked" not in draft.payload


async def test_a_plan_offer_parks_nothing_and_waits_a_day(store):
    older = _clarify(store)
    await open_items.open_item(USER, pending.PLAN_OFFER_KIND, {"question": "plan a trip"})
    assert not older.payload.get("parked") and store.live()[0].ttl == 24 * 60


async def test_a_tools_question_parks_the_clarifying_questions_too(store):
    older = _clarify(store)
    text, _ = await awaiting.ask(USER, "draft_send_email", "the email", [], {"messages": [HumanMessage("email x")]})
    assert older.payload["parked"] is True
    assert store.live()[0].ttl == get_settings().agent.pending_action_ttl_minutes


def test_a_parked_item_says_so_to_the_matcher():
    row = SimpleNamespace(id=uuid.uuid4(), kind=pending.CLARIFY_KIND,
                          payload={"question": "Which role?", "request": "prepare for lld", "parked": True})
    assert "(parked" in pending.describe(row)
    assert "Prefer the newest item that is not parked" in confirm._PROMPT


# --- a tap goes exactly to its item ------------------------------------------------

async def test_just_suggest_closes_its_own_question_and_tells_the_agent(store):
    item = _clarify(store)
    result = await open_items.handle_tap(USER, pending.ref(item), pending.JUST_SUGGEST_ANSWER)
    assert result.reply is None and result.note.startswith(open_items.ANSWERED_PREFIX)
    assert "just suggest" in result.note and "prepare for lld" in result.note
    assert item.status == PendingActionStatus.EXECUTED


async def test_just_suggest_never_touches_a_waiting_email(store):
    """The live bug: the tap went to the email waiting for its content."""
    email = store.add(pending.AWAITING_KIND, {"action": "the email", "question": "What should the email say?"})
    item = _clarify(store)
    await open_items.handle_tap(USER, pending.ref(item), pending.JUST_SUGGEST_ANSWER)
    assert email.status == PendingActionStatus.PENDING and item.status == PendingActionStatus.EXECUTED


async def test_make_it_a_plan_and_no_thanks(store):
    offer = store.add(pending.PLAN_OFFER_KIND, {"question": "plan a trip to Kerala"})
    result = await open_items.handle_tap(USER, pending.ref(offer), pending.MAKE_PLAN_ANSWER)
    assert "make_plan=true" in result.note and "Kerala" in result.note
    other = store.add(pending.PLAN_OFFER_KIND, {"question": "learn guitar"})
    result = await open_items.handle_tap(USER, pending.ref(other), "n")
    assert result.reply == open_items.NO_PLAN and other.status == PendingActionStatus.EXECUTED


async def test_finish_it_asks_the_parked_question_again_with_its_button(store):
    item = _clarify(store)
    item.payload["parked"] = True
    result = await open_items.handle_tap(USER, pending.ref(item), open_items.RESUME)
    assert result.reply == "1. Which role?\n2. When?"
    assert result.buttons == [open_items.button(pending.ref(item), pending.JUST_SUGGEST_ANSWER, "Just suggest")]
    assert item.payload["parked"] is False and item.status == PendingActionStatus.PENDING


async def test_drop_it_cancels_only_that_item(store):
    keep = _clarify(store, "learn guitar")
    item = _clarify(store)
    result = await open_items.handle_tap(USER, pending.ref(item), open_items.DROP)
    assert result.reply == open_items.DROPPED
    assert item.status == PendingActionStatus.CANCELLED and keep.status == PendingActionStatus.PENDING


async def test_a_tap_on_an_expired_or_closed_item_says_so(store):
    item = _clarify(store)
    item.status = PendingActionStatus.EXECUTED
    assert (await open_items.handle_tap(USER, pending.ref(item), pending.JUST_SUGGEST_ANSWER)).reply == open_items.NOT_OPEN
    assert (await open_items.handle_tap(USER, "deadbeef", open_items.DROP)).reply == open_items.NOT_OPEN


# --- the resume offer: buttons, once ---------------------------------------------------

async def test_a_parked_item_is_offered_once_with_finish_and_drop_buttons(store):
    item = _clarify(store)
    item.payload["parked"] = True
    text, buttons = await open_items.resume_offer(USER)
    ref = pending.ref(item)
    assert "prepare for lld" in text and "want to finish it?" in text
    assert buttons == [{"id": f"oi:{ref}:resume", "title": "Finish it"}, {"id": f"oi:{ref}:drop", "title": "Drop it"}]
    assert await open_items.resume_offer(USER) is None                  # asked once


async def test_nothing_parked_nothing_offered(store):
    _clarify(store)
    assert await open_items.resume_offer(USER) is None


# --- the agent entry point ------------------------------------------------------------

class _Graph:
    def __init__(self, messages=None):
        self.seen = []
        self.messages = messages

    async def ainvoke(self, state, config):
        self.seen.append(state["messages"][0].content)
        return {"messages": self.messages or [HumanMessage("q"), AIMessage("answer")]}


@pytest.fixture
def agent(monkeypatch, store):
    graph = _Graph()
    decided = []

    async def decide(graph_, user_id, question):
        decided.append(question)
        return confirm.UNRELATED

    async def no_timezone(user_id, phone):
        return None, "unknown"

    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_reminders=False: graph)
    monkeypatch.setattr(graph_module, "_decide_waiting", decide)
    monkeypatch.setattr(graph_module, "resolve_timezone", no_timezone)
    monkeypatch.setattr(get_settings().agent, "open_items_enabled", True)
    return SimpleNamespace(graph=graph, decided=decided)


async def test_a_drop_tap_is_answered_directly_without_the_matcher_or_the_agent(agent, store):
    item = _clarify(store)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", f"oi:{pending.ref(item)}:drop")
    assert reply.text == open_items.DROPPED
    assert agent.decided == [] and agent.graph.seen == []


async def test_a_just_suggest_tap_runs_the_agent_with_its_note(agent, store):
    store.add(pending.AWAITING_KIND, {"action": "the email", "question": "What should the email say?"})
    item = _clarify(store)
    await graph_module.ainvoke_agent(USER, "910000000000", f"oi:{pending.ref(item)}:s")
    [content] = agent.graph.seen
    assert content.startswith(f"{open_items.ANSWERED_PREFIX} {pending.ref(item)} clarifying questions")
    assert agent.decided == []                                       # the matcher never sees a tap


async def test_typed_answers_to_the_questions_close_them(agent, store, monkeypatch):
    item = _clarify(store)

    async def decide(graph_, user_id, question):
        return confirm.Decision("answer", item=pending.ref(item), answer=pending.DETAILS_ANSWER)

    monkeypatch.setattr(graph_module, "_decide_waiting", decide)
    await graph_module.ainvoke_agent(USER, "910000000000", "backend role, in two weeks")
    [content] = agent.graph.seen
    assert content.startswith(open_items.ANSWERED_PREFIX) and content.endswith("backend role, in two weeks")
    assert item.status == PendingActionStatus.EXECUTED


async def test_a_typed_no_to_the_questions_is_answered_by_code_not_the_agent(agent, store, monkeypatch):
    item = _clarify(store)

    async def decide(graph_, user_id, question):
        return confirm.Decision("answer", item=pending.ref(item), answer="n")

    monkeypatch.setattr(graph_module, "_decide_waiting", decide)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "never mind")
    assert reply.text == open_items.DROPPED and agent.graph.seen == []
    assert item.status == PendingActionStatus.EXECUTED


async def test_not_clear_which_item_code_asks_naming_them_and_the_agent_never_runs(agent, store, monkeypatch):
    store.add(pending.AWAITING_KIND, {"action": "the email", "question": "What should the email say?"})
    _clarify(store)

    async def decide(graph_, user_id, question):
        return confirm.Decision("ask")

    monkeypatch.setattr(graph_module, "_decide_waiting", decide)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "yes")
    assert reply.text.startswith(confirm.WHICH_ONE) and reply.text.count("\n- ") == 2
    assert agent.graph.seen == []


async def test_the_resume_offer_follows_a_reply_that_asked_nothing(agent, store):
    item = _clarify(store)
    item.payload["parked"] = True
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "what's the capital of France?")
    assert [m.text for m in reply.messages][0] == "answer"
    assert [b["title"] for b in reply.messages[-1].buttons] == ["Finish it", "Drop it"]


async def test_no_resume_offer_when_this_reply_asks_a_question(agent, store):
    item = _clarify(store)
    item.payload["parked"] = True
    asked = ToolMessage("q", tool_call_id="t", name="draft_send_email",
                        artifact={"kind": awaiting.TOOL_QUESTION_KIND, "text": "What should the email say?"})
    agent.graph.messages = [HumanMessage("email x"), asked]
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "email x")
    assert [m.text for m in reply.messages] == ["What should the email say?"]
    assert not item.payload.get("resume_offered")


async def test_with_open_items_off_a_tap_id_is_just_text(agent, monkeypatch):
    monkeypatch.setattr(get_settings().agent, "open_items_enabled", False)
    await graph_module.ainvoke_agent(USER, "910000000000", "oi:0123abcd:s")
    assert agent.decided == ["oi:0123abcd:s"]


# --- the answer steps --------------------------------------------------------------------

def test_after_their_answers_the_questions_are_never_asked_again():
    ctx = SimpleNamespace(state={"messages": [HumanMessage(
        f"{open_items.ANSWERED_PREFIX} 0123abcd clarifying questions about \"lld\" (topic career) - they said just "
        "suggest] Just suggest - go ahead and assume the rest.")]})
    assert step02_clarify._just_answered(ctx)
    assert not step02_clarify._just_answered(SimpleNamespace(state={"messages": [HumanMessage("prepare for lld")]}))
    check = SimpleNamespace(**{f: None for f in in_answer.Check.__dataclass_fields__})
    check.ask, check.assumed = ("Which role?",), ()
    done = in_answer.answered(in_answer.Check(**check.__dict__))
    assert done.ask == () and done.assumed == ("Which role?",) and done.asked_before


def test_open_items_are_on_by_default():
    assert get_settings().agent.__class__().open_items_enabled is True
