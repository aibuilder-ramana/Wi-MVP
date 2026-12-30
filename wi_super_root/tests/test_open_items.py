"""Open items (agent/waiting/open_items.py): every question Wi is
waiting on is one item; buttons carry the item's id so a tap goes exactly
to its question; a newer question parks the older one, and Wi offers once
to finish it with [Finish it] [Drop it] buttons.

Live 2026-12-04: "Just suggest" on interview questions was taken as the
content of an email that was waiting. All on a fake store - no database,
no model calls."""
import itertools
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_common.db.models import PendingActionStatus
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.clarify import question as clarify_question
from wi_super_root.agent.memory.chat import threads
from wi_super_root.agent.reply import handle as reply_handle
from wi_super_root.agent.reply import router as confirm
from wi_super_root.agent.waiting import open_items
from wi_super_root.agent.waiting import store as pending
from wi_super_root.config import get_settings

# The real functions - conftest stubs them for every other test.
REAL = {name: getattr(open_items, name) for name in ("open_item", "park_older")}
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
                              created_at=next(_clock), expires_at=datetime.now(UTC) + timedelta(minutes=15))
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

    async def any_item(session, user_id, ref):
        return pending.find(s.rows, ref)

    async def create_pending_action(user_id, kind, payload, ttl):
        row = s.add(kind, payload)
        row.ttl = ttl
        return row

    monkeypatch.setattr(open_items, "db_manager", SimpleNamespace(session=session))
    monkeypatch.setattr(pending, "live_items", live_items)
    monkeypatch.setattr(pending, "any_item", any_item)
    monkeypatch.setattr(pending, "create_pending_action", create_pending_action)
    monkeypatch.setattr(missing_details, "create_pending_action", create_pending_action)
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
    text, _ = await missing_details.ask(USER, "draft_send_email", "the email", [], {"messages": [HumanMessage("email x")]})
    assert older.payload["parked"] is True
    assert store.live()[0].ttl == get_settings().agent.pending_action_ttl_minutes


def test_a_parked_item_says_so_to_the_matcher():
    row = SimpleNamespace(id=uuid.uuid4(), kind=pending.CLARIFY_KIND,
                          payload={"question": "Which role?", "request": "prepare for lld", "parked": True})
    assert "(parked" in pending.describe(row)
    assert "prefer the newest item that is not parked" in confirm._PROMPT


# --- a tap goes exactly to its item (agent/reply/handle.py) ----------------------------

CONFIG = {"configurable": {"user_id": USER, "from_number": "910000000000"}}


async def test_just_suggest_closes_its_own_question_and_answers_it_in_code(store):
    item = _clarify(store)
    plan = await reply_handle.for_tap(USER, pending.ref(item), pending.JUST_SUGGEST_ANSWER, CONFIG)
    assert plan.answer == "i want to prepare for lld" and plan.details == reply_handle.JUST_SUGGEST_DETAILS
    assert plan.words == "Just suggest - go ahead and assume the rest."
    assert item.status == PendingActionStatus.EXECUTED


async def test_just_suggest_never_touches_a_waiting_email(store):
    """The live bug: the tap went to the email waiting for its content."""
    email = store.add(pending.AWAITING_KIND, {"action": "the email", "question": "What should the email say?"})
    item = _clarify(store)
    await reply_handle.for_tap(USER, pending.ref(item), pending.JUST_SUGGEST_ANSWER, CONFIG)
    assert email.status == PendingActionStatus.PENDING and item.status == PendingActionStatus.EXECUTED


async def test_make_it_a_plan_and_no_thanks(store):
    offer = store.add(pending.PLAN_OFFER_KIND, {"question": "plan a trip to Kerala"})
    plan = await reply_handle.for_tap(USER, pending.ref(offer), pending.MAKE_PLAN_ANSWER, CONFIG)
    assert plan.answer == "plan a trip to Kerala" and plan.make_plan
    other = store.add(pending.PLAN_OFFER_KIND, {"question": "learn guitar"})
    plan = await reply_handle.for_tap(USER, pending.ref(other), "n", CONFIG)
    assert plan.reply.text == open_items.NO_PLAN and other.status == PendingActionStatus.EXECUTED


async def test_finish_it_asks_the_parked_question_again_with_its_button(store):
    item = _clarify(store)
    item.payload["parked"] = True
    plan = await reply_handle.for_tap(USER, pending.ref(item), open_items.RESUME, CONFIG)
    [message] = plan.reply.messages
    assert message.text == "1. Which role?\n2. When?"
    assert message.buttons == [open_items.button(pending.ref(item), pending.JUST_SUGGEST_ANSWER, "Just suggest")]
    assert item.payload["parked"] is False and item.status == PendingActionStatus.PENDING


async def test_drop_it_cancels_only_that_item(store):
    keep = _clarify(store, "learn guitar")
    item = _clarify(store)
    plan = await reply_handle.for_tap(USER, pending.ref(item), open_items.DROP, CONFIG)
    assert plan.reply.text == open_items.DROPPED
    assert item.status == PendingActionStatus.CANCELLED and keep.status == PendingActionStatus.PENDING


async def test_a_tap_on_a_closed_item_says_what_happened_to_it(store):
    done, dropped, edited = _clarify(store), _clarify(store), store.add("send_email", {"to": "a@x.test"})
    done.status = PendingActionStatus.EXECUTED
    dropped.status = PendingActionStatus.CANCELLED
    edited.status, edited.payload["superseded"] = PendingActionStatus.CANCELLED, True
    tap = reply_handle.for_tap
    assert (await tap(USER, pending.ref(done), pending.JUST_SUGGEST_ANSWER, CONFIG)).reply.text == open_items.ALREADY_DONE
    assert (await tap(USER, pending.ref(dropped), pending.JUST_SUGGEST_ANSWER, CONFIG)).reply.text == open_items.WAS_CANCELLED
    assert (await tap(USER, pending.ref(edited), "y", CONFIG)).reply.text == open_items.NEWER_VERSION
    assert (await tap(USER, "deadbeef", open_items.DROP, CONFIG)).reply.text == open_items.NOT_OPEN    # deleted long ago


@pytest.mark.parametrize("swept", [False, True])
async def test_a_tap_on_a_timed_out_question_reopens_and_answers_it(store, monkeypatch, swept):
    """Kept inactive, not deleted: the button on the old message still works."""
    offer = store.add(pending.PLAN_OFFER_KIND, {"question": "Prepare for the IAS exam", "parked": True})
    offer.expires_at = datetime.now(UTC) - timedelta(hours=2)
    if swept:                                                                    # the retention sweep marked it
        offer.status, offer.payload["timed_out"] = PendingActionStatus.EXPIRED, True
    answered = []

    async def answer_item(user_id, item, code, request, config, message=""):
        answered.append((item.status, code))
        return reply_handle.Plan(tool="plan")

    monkeypatch.setattr(reply_handle, "_answer_item", answer_item)
    await reply_handle.for_tap(USER, pending.ref(offer), pending.MAKE_PLAN_ANSWER, CONFIG)
    assert answered == [(PendingActionStatus.PENDING, pending.MAKE_PLAN_ANSWER)]
    assert offer.expires_at > datetime.now(UTC) and offer.payload["parked"] is False


async def test_a_question_its_owner_expired_is_never_reopened(store):
    suggestion = store.add("nudge_deadline_suggestion", {"question": "Bill due Friday - remind you Thursday?"})
    suggestion.status = PendingActionStatus.EXPIRED                              # wi_nudges: the deadline passed
    assert (await reply_handle.for_tap(USER, pending.ref(suggestion), "y", CONFIG)).reply.text == open_items.NOT_OPEN


async def test_yes_and_no_on_a_draft_are_carried_out_in_code(store, monkeypatch):
    draft = store.add("send_email", {"to": "a@x.test", "subject": "Hi"})
    done = []

    async def carry_out(config, item="", answer="y"):
        done.append(("yes", item, answer))
        return "Sent the email to a@x.test.", None

    async def cancel(config, item=""):
        done.append(("no", item))
        return "Cancelled - the email was not sent.", None

    monkeypatch.setattr(reply_handle.drafts, "carry_out", carry_out)
    monkeypatch.setattr(reply_handle.drafts, "cancel", cancel)
    ref = pending.ref(draft)
    assert (await reply_handle.for_tap(USER, ref, "y", CONFIG)).reply.text == "Sent the email to a@x.test."
    assert (await reply_handle.for_tap(USER, ref, "n", CONFIG)).reply.text == "Cancelled - the email was not sent."
    assert done == [("yes", ref, "y"), ("no", ref)]


# --- the agent entry point ------------------------------------------------------------

class _Graph:
    def __init__(self, messages=None):
        self.seen = []
        self.recorded = []
        self.messages = messages

    async def ainvoke(self, state, config):
        self.seen.append(state["messages"][0].content)
        return {"messages": self.messages or [HumanMessage("q"), AIMessage("answer")]}

    async def aupdate_state(self, config, values, as_node=None):
        self.recorded.append(values["messages"])


@pytest.fixture
def agent(monkeypatch, store):
    graph = _Graph()
    routed, calls = [], []

    async def route(graph_, user_id, question):
        routed.append(question)
        return confirm.NEW, []

    async def no_timezone(user_id, phone):
        return None, "unknown"

    async def no_thread(graph_, thread_id):
        return []

    async def get_answer(question, details, config, state, *, make_plan=False, answered=False):
        calls.append((question, details, make_plan, answered))
        return f"answer to {question}", None

    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_reminders=False: graph)
    monkeypatch.setattr(graph_module, "_route", route)
    monkeypatch.setattr(graph_module, "resolve_timezone", no_timezone)
    monkeypatch.setattr(graph_module.memory_context, "load_thread", no_thread)
    monkeypatch.setattr(graph_module.answers, "answer", get_answer)
    monkeypatch.setattr(get_settings().agent, "open_items_enabled", True)
    return SimpleNamespace(graph=graph, routed=routed, answered=calls)


async def test_a_drop_tap_is_answered_directly_without_the_router_or_the_agent(agent, store):
    item = _clarify(store)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", f"oi:{pending.ref(item)}:drop")
    assert reply.text == open_items.DROPPED
    assert agent.routed == [] and agent.graph.seen == []
    assert [m.content for m in agent.graph.recorded[0]] == ["Drop it", open_items.DROPPED]   # in the chat


async def test_a_just_suggest_tap_answers_in_code_and_is_recorded_as_a_get_answer_call(agent, store):
    store.add(pending.AWAITING_KIND, {"action": "the email", "question": "What should the email say?"})
    item = _clarify(store)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", f"oi:{pending.ref(item)}:s")
    assert reply.text == "answer to i want to prepare for lld"
    assert agent.answered == [("i want to prepare for lld", reply_handle.JUST_SUGGEST_DETAILS, False, True)]
    assert agent.routed == [] and agent.graph.seen == []             # neither the router nor the agent
    recorded = agent.graph.recorded[0]
    assert [type(m).__name__ for m in recorded] == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"]
    assert recorded[2].name == "get_answer"


async def test_typed_answers_to_the_questions_close_them_and_use_the_complete_request(agent, store, monkeypatch):
    item = _clarify(store)

    async def route(graph_, user_id, question):
        return confirm.Decision("answer", item=pending.ref(item), answer=pending.DETAILS_ANSWER,
                                request="Prepare for an LLD interview for a backend role in two weeks"), []

    monkeypatch.setattr(graph_module, "_route", route)
    await graph_module.ainvoke_agent(USER, "910000000000", "backend role, in two weeks")
    # Built in code from the saved question and the user's own words - not the router's rewrite.
    complete = "i want to prepare for lld\n1. Which role?\n2. When?\nTheir answers: backend role, in two weeks"
    assert agent.answered == [(complete, "", False, True)]
    assert agent.graph.seen == [] and item.status == PendingActionStatus.EXECUTED


MAJOR = "What should my child major in?"
MAJOR_QUESTIONS = "1. Main interests?\n2. Subjects they excel in?\n3. How important are job prospects?"
MAJOR_ANSWERS = "1. arts\n2. animals and wildlife\n3. somewhat important"


@pytest.mark.parametrize("channel", ["whatsapp", "web"])
async def test_answers_to_wis_questions_keep_the_question_on_every_channel(agent, store, monkeypatch, channel):
    """Live 2026-12-20, web: the answers were read against the WhatsApp
    thread and the router's rewrite, and "What should my child major in?"
    was answered as a hobby. The same question and answers must reach the
    answer the same way on WhatsApp and in a web chat."""
    item = store.add(pending.CLARIFY_KIND, {"topic": "choosing_major", "question": MAJOR_QUESTIONS,
                                            "request": MAJOR, "original": MAJOR})
    chat = uuid.uuid4()
    threads_read = []

    async def route(graph_, user_id, question):
        return confirm.Decision("answer", item=pending.ref(item), answer=pending.DETAILS_ANSWER,
                                request="Explore a hobby combining arts and wildlife"), []

    async def thread(graph_, thread_id):
        threads_read.append(thread_id)
        return []

    monkeypatch.setattr(graph_module, "_route", route)
    monkeypatch.setattr(graph_module.memory_context, "load_thread", thread)
    with threads.on_channel(threads.WEB if channel == "web" else threads.WHATSAPP, chat if channel == "web" else None):
        await graph_module.ainvoke_agent(USER, "910000000000", MAJOR_ANSWERS)
    assert agent.answered == [(f"{MAJOR}\n{MAJOR_QUESTIONS}\nTheir answers: {MAJOR_ANSWERS}", "", False, True)]
    assert threads_read == [threads.web_thread(chat) if channel == "web" else str(USER)]   # this chat's words


async def test_just_suggest_answers_the_saved_question(store):
    item = store.add(pending.CLARIFY_KIND, {"question": MAJOR_QUESTIONS, "request": "my kid", "original": MAJOR})
    plan = await reply_handle.for_tap(USER, pending.ref(item), pending.JUST_SUGGEST_ANSWER, CONFIG)
    assert plan.answer == MAJOR and plan.details == reply_handle.JUST_SUGGEST_DETAILS


def test_a_reply_that_already_restates_the_question_is_kept_as_typed():
    payload = {"question": MAJOR_QUESTIONS, "original": MAJOR}
    typed = f"{MAJOR} She loves arts and animals"
    assert reply_handle.complete_answer(payload, typed, "") == typed
    assert reply_handle.complete_answer({}, "", "the router's request") == "the router's request"   # nothing saved


async def test_an_answer_with_a_new_request_runs_the_agent_on_the_rest(agent, store, monkeypatch):
    item = _clarify(store)

    async def route(graph_, user_id, question):
        return confirm.Decision("answer", item=pending.ref(item), answer=pending.JUST_SUGGEST_ANSWER,
                                rest="what's on tomorrow?"), []

    monkeypatch.setattr(graph_module, "_route", route)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "you decide. and what's on tomorrow?")
    assert [m.text for m in reply.messages] == ["answer to i want to prepare for lld", "answer"]
    assert agent.graph.seen == ["what's on tomorrow?"]


@pytest.mark.parametrize(("decision", "text"), [
    (confirm.Decision("ack", reply="You're welcome!"), "You're welcome!"),
    (confirm.Decision("ack"), reply_handle.ACK),
])
async def test_thanks_never_reach_the_agent(agent, store, monkeypatch, decision, text):
    waiting = _clarify(store)

    async def route(graph_, user_id, question):
        return decision, []

    monkeypatch.setattr(graph_module, "_route", route)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "thanks")
    assert reply.text == text and agent.graph.seen == []
    assert waiting.status == PendingActionStatus.PENDING                  # what was waiting stays waiting


async def test_what_the_router_calls_rubbish_goes_to_the_agent_with_the_conversation(agent, store, monkeypatch):
    """Live 2026-12-16: "send now", after an email that was waiting for Google,
    was read as rubbish and answered "Sorry, I didn't get that" in code."""
    async def route(graph_, user_id, question):
        return confirm.Decision("rubbish"), []

    monkeypatch.setattr(graph_module, "_route", route)
    await graph_module.ainvoke_agent(USER, "910000000000", "send now")
    assert agent.graph.seen == ["send now"]


async def test_not_clear_which_item_code_asks_naming_them(agent, store, monkeypatch):
    items = [pending.Item("aaaa1111", "an email to Ravi", pending.YES_NO), pending.Item("bbbb2222", "the dentist", pending.YES_NO)]

    async def route(graph_, user_id, question):
        return confirm.Decision("which"), items

    monkeypatch.setattr(graph_module, "_route", route)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "yes")
    assert reply.text == "Which one do you mean?\n\n1. an email to Ravi\n2. the dentist" and agent.graph.seen == []
    assert [b["title"] for b in reply.messages[0].buttons][-1] == "Something new"


async def test_a_waiting_item_is_never_offered_back_after_an_answer(agent, store):
    """Owner, 2026-12-15: no "... still waiting - want to finish it?" [Finish it] [Drop it]."""
    item = _clarify(store)
    item.payload["parked"] = True
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "what's the capital of France?")
    assert [m.text for m in reply.messages] == ["answer"]
    assert not any(b["title"] in ("Finish it", "Drop it") for m in reply.messages for b in m.buttons)
    assert item.payload.get("parked") is True                            # still waiting, on the list


async def test_with_open_items_off_a_tap_id_is_just_text(agent, monkeypatch):
    monkeypatch.setattr(get_settings().agent, "open_items_enabled", False)
    await graph_module.ainvoke_agent(USER, "910000000000", "oi:0123abcd:s")
    assert agent.routed == ["oi:0123abcd:s"]


# --- the answer steps --------------------------------------------------------------------

def test_after_their_answers_the_questions_are_never_asked_again():
    check = SimpleNamespace(**{f: None for f in clarify_question.Check.__dataclass_fields__})
    check.ask, check.assumed = ("Which role?",), ()
    done = clarify_question.answered(clarify_question.Check(**check.__dict__))
    assert done.ask == () and done.assumed == ("Which role?",) and done.asked_before


def test_open_items_are_on_by_default():
    assert get_settings().agent.__class__().open_items_enabled is True


# --- one message answering several waiting items -----------------------------------

async def test_two_answers_in_one_message_are_both_carried_out_and_the_message_recorded_once(agent, store, monkeypatch):
    questions = _clarify(store)
    plan_offer = store.add(pending.PLAN_OFFER_KIND, {"question": "Get fit in 3 months"})

    async def route(graph_, user_id, question):
        return confirm.Decision("answer", item=pending.ref(questions), answer=pending.JUST_SUGGEST_ANSWER,
                                more=(confirm.Decision("answer", pending.ref(plan_offer), pending.MAKE_PLAN_ANSWER),)), []

    monkeypatch.setattr(graph_module, "_route", route)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "you decide, and yes make the fitness one a plan")
    assert [m.text for m in reply.messages] == ["answer to i want to prepare for lld", "answer to Get fit in 3 months"]
    assert [(q, plan) for q, _, plan, _ in agent.answered] == [("i want to prepare for lld", False), ("Get fit in 3 months", True)]
    assert agent.graph.seen == []                                                   # no agent
    humans = [m for record in agent.graph.recorded for m in record if isinstance(m, HumanMessage)]
    assert [m.content for m in humans] == ["you decide, and yes make the fitness one a plan"]   # once
    assert questions.status == plan_offer.status == PendingActionStatus.EXECUTED


async def test_a_part_only_the_agent_can_finish_runs_it_once_first_then_the_rest_in_code(agent, store, monkeypatch):
    lookup = store.add(pending.AWAITING_KIND, {"tool": "find_free_slots", "action": "your free time", "question": "Which week?"})
    questions = _clarify(store)

    async def route(graph_, user_id, question):
        return confirm.Decision("answer", item=pending.ref(lookup), answer=pending.DETAILS_ANSWER, context="your free time",
                                rest="what's on tomorrow?",
                                more=(confirm.Decision("answer", pending.ref(questions), pending.JUST_SUGGEST_ANSWER),)), []

    monkeypatch.setattr(graph_module, "_route", route)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "next week. you decide the rest. what's on tomorrow?")
    [seen] = agent.graph.seen                                                         # the agent once, on the whole message
    assert seen.startswith("[Pending-action classifier: DETAILS") and seen.endswith("what's on tomorrow?")
    assert [m.text for m in reply.messages] == ["answer", "answer to i want to prepare for lld"]
    humans = [m for record in agent.graph.recorded for m in record if isinstance(m, HumanMessage)]
    assert humans == []                                                               # the agent run recorded it


async def test_the_router_sees_at_most_the_newest_waiting_items(monkeypatch):
    many = [pending.Item(f"{i:08x}", f"item {i}", pending.YES_NO) for i in range(graph_module.MAX_WAITING_IN_PROMPT + 5)]
    seen = {}

    async def waiting(user_id):
        return many

    async def no_thread(graph_, thread_id):
        return []

    async def decide(message, recent, items, *, user_id):
        seen["items"] = items
        return confirm.NEW

    monkeypatch.setattr(graph_module.pending, "candidates", waiting)
    monkeypatch.setattr(graph_module.pending, "as_items", lambda rows: rows)
    monkeypatch.setattr(graph_module.memory_context, "load_thread", no_thread)
    monkeypatch.setattr(graph_module.router, "decide", decide)
    _, items = await graph_module._route(None, USER, "yes")
    assert len(items) == graph_module.MAX_WAITING_IN_PROMPT and items[0].ref == many[0].ref


async def test_the_router_reads_the_web_chats_own_words(monkeypatch):
    read = []

    async def waiting(user_id):
        return [SimpleNamespace(timed_out=False)]          # one waiting item

    async def thread(graph_, thread_id):
        read.append(thread_id)
        return []

    async def decide(message, recent, items, *, user_id):
        return confirm.NEW

    monkeypatch.setattr(graph_module.pending, "candidates", waiting)
    monkeypatch.setattr(graph_module.pending, "as_items", lambda found: list(found))
    monkeypatch.setattr(graph_module.memory_context, "load_thread", thread)
    monkeypatch.setattr(graph_module.router, "decide", decide)
    chat = uuid.uuid4()
    with threads.on_channel(threads.WEB, chat):
        await graph_module._route(None, USER, "1. arts")
    await graph_module._route(None, USER, "1. arts")
    assert read == [threads.web_thread(chat), str(USER)]


async def test_nothing_waiting_goes_straight_to_the_agent_without_the_router(monkeypatch):
    # Owner, 2026-12-30: "retry the above prompt" with nothing waiting isn't a reply - it goes
    # to the agent as a message, which has the conversation to know what "above" is.
    async def waiting(user_id):
        return []

    async def decide(message, recent, items, *, user_id):
        raise AssertionError("the router is not asked when nothing is waiting")

    monkeypatch.setattr(graph_module.pending, "candidates", waiting)
    monkeypatch.setattr(graph_module.router, "decide", decide)
    decision, items = await graph_module._route(None, USER, "retry the above prompt")
    assert decision.decision == "new" and items == []


async def test_changing_a_draft_closes_the_old_one_after_the_agent_drafts_again(agent, monkeypatch):
    superseded, order = [], []

    async def route(graph_, user_id, question):
        return confirm.Decision("modify", "aaaa1111"), []

    async def supersede(user_id, ref):
        order.append("supersede")
        superseded.append(ref)
        return True

    original = agent.graph.ainvoke

    async def ainvoke(state, config):
        order.append("agent")
        return await original(state, config)

    monkeypatch.setattr(graph_module, "_route", route)
    monkeypatch.setattr(graph_module.pending, "supersede", supersede)
    monkeypatch.setattr(agent.graph, "ainvoke", ainvoke)
    await graph_module.ainvoke_agent(USER, "910000000000", "make it 4pm")
    assert order == ["agent", "supersede"] and superseded == ["aaaa1111"]       # the agent re-drafts first


async def test_an_undo_tap_goes_straight_to_its_email_without_the_router_or_the_agent(agent, store, monkeypatch):
    email = store.add("send_email", {"to": "a@b.test", "subject": "Hi", "send_at": "2026-12-07T10:00:20+00:00"})
    undone = []

    async def undo(user_id, ref):
        undone.append(ref)
        return "Okay - I didn't send it."

    monkeypatch.setattr(reply_handle.undo_send, "undo", undo)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", f"oi:{pending.ref(email)}:u")
    assert reply.text == "Okay - I didn't send it." and undone == [pending.ref(email)]
    assert agent.routed == [] and agent.graph.seen == []
    assert [m.content for m in agent.graph.recorded[0]] == ["Undo", "Okay - I didn't send it."]


async def test_show_it_again_brings_back_the_item_with_its_buttons(store):
    draft = store.add("send_email", {"to": "a@b.test", "subject": "Hi"})
    text, buttons = await open_items.show_again(USER, draft)
    assert text == "Still waiting: an email to a@b.test with subject 'Hi'." and [b["title"] for b in buttons] == ["Yes", "No"]
    queued = store.add("send_email", {"to": "a@b.test", "subject": "Hi", "send_at": "2026-12-07T10:00:20+00:00"})
    assert [b["title"] for b in (await open_items.show_again(USER, queued))[1]] == ["Undo"]


async def test_a_repeat_with_nothing_waiting_goes_to_the_agent(agent, store, monkeypatch):
    # Owner, 2026-12-30: "retry last prompt again" was read as "show it again" and got the
    # dead end "Nothing is waiting for your answer right now." - now the agent takes it,
    # with the conversation, and redoes the last request.
    async def route(graph_, user_id, question):
        return confirm.Decision("repeat"), []

    async def nothing(session, user_id):
        return []

    monkeypatch.setattr(graph_module, "_route", route)
    monkeypatch.setattr(reply_handle.pending, "live_items", nothing)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "retry last prompt again")
    assert agent.graph.seen == ["retry last prompt again"]
    assert "Nothing is waiting" not in (reply.text or "")


# --- answer or new? Wi asks, then carries the saved message on --------------------------------------

async def _asked_check(store):
    email = store.add(pending.AWAITING_KIND, {"tool": "draft_send_email", "question": "What should the email say?",
                                               "request": "send email to friend@x.test"})
    decision = confirm.Decision("check", pending.ref(email), pending.DETAILS_ANSWER)
    items = pending.as_items([email])
    plan = await reply_handle.for_decision(decision, items, USER, CONFIG, "i want to prepare for ias exam")
    check = next(r for r in store.rows if r.kind == pending.REPLY_CHECK_KIND)
    return email, check, plan


async def test_unsure_wi_asks_answer_or_new_with_two_buttons_naming_the_item(store):
    email, check, plan = await _asked_check(store)
    text = plan.reply.text
    assert text.startswith('Just checking - is "i want to prepare for ias exam" your answer to this, or something new?')
    assert text.endswith("What should the email say?")
    assert [b["title"] for b in plan.reply.messages[0].buttons] == ["For the email", "Something new"]
    assert check.payload["message"] == "i want to prepare for ias exam" and email.status == PendingActionStatus.PENDING


async def test_something_new_runs_the_saved_message_as_a_new_request(store):
    email, check, _ = await _asked_check(store)
    plan = await reply_handle.for_tap(USER, pending.ref(check), pending.NEW_THING_ANSWER, CONFIG)
    assert plan.agent_runs and plan.words == "i want to prepare for ias exam"     # the agent gets the original message
    assert check.status == PendingActionStatus.EXECUTED and email.status == PendingActionStatus.PENDING


async def test_its_for_that_answers_the_item_with_the_saved_message(store, monkeypatch):
    email, check, _ = await _asked_check(store)
    seen = {}

    async def answer(user_id, payload, reply, config):
        seen["reply"] = reply
        return "Draft ready - send it?", None

    monkeypatch.setattr(reply_handle.clarify, "answer", answer)
    plan = await reply_handle.for_tap(USER, pending.ref(check), pending.FOR_THAT_ANSWER, CONFIG)
    assert seen["reply"] == "i want to prepare for ias exam" and plan.reply.text == "Draft ready - send it?"
    assert plan.words == "i want to prepare for ias exam" and check.status == PendingActionStatus.EXECUTED


def test_the_for_button_names_the_item_and_fits_whatsapp():
    labels = [*reply_handle._FOR_TOOL.values(), *reply_handle._FOR_KIND.values(), reply_handle._for_label(None)]
    assert all(len(label) <= 20 for label in labels)
    offer = SimpleNamespace(kind=pending.PLAN_OFFER_KIND, payload={})
    assert reply_handle._for_label(offer) == "Yes, make a plan"


async def test_its_for_that_still_works_after_the_email_question_timed_out(store, monkeypatch):
    email, check, _ = await _asked_check(store)
    email.expires_at = datetime.now(UTC) - timedelta(minutes=1)

    async def answer(user_id, payload, reply, config):
        return "Draft ready - send it?", None

    monkeypatch.setattr(reply_handle.clarify, "answer", answer)
    plan = await reply_handle.for_tap(USER, pending.ref(check), pending.FOR_THAT_ANSWER, CONFIG)
    assert plan.reply.text == "Draft ready - send it?" and email.expires_at > datetime.now(UTC)


# --- buttons wherever there is a choice ----------------------------------------------------------------

async def test_a_likely_answer_button_on_a_clarifying_question_answers_it(store):
    item = store.add(pending.CLARIFY_KIND, {"question": "Your child's age? (Under 5 / 5-10 / Older)", "ask": "Your child's age?",
                                            "options": ["Under 5", "5-10"], "request": "which school is best?"})
    plan = await reply_handle.for_tap(USER, pending.ref(item), "ob", CONFIG)
    assert plan.answer == "which school is best? (Your child's age? 5-10)" and plan.words == "5-10"
    assert item.status == PendingActionStatus.EXECUTED


async def test_a_likely_answer_button_on_a_tools_question_fills_the_detail(store, monkeypatch):
    item = store.add(pending.AWAITING_KIND, {"tool": "draft_create_event", "question": "What's it for?",
                                             "options": ["A call", "A meeting"]})
    seen = {}

    async def answer(user_id, payload, reply, config):
        seen["reply"] = reply
        return "Draft ready - Call. Create it?", None

    monkeypatch.setattr(reply_handle.clarify, "answer", answer)
    plan = await reply_handle.for_tap(USER, pending.ref(item), "oa", CONFIG)
    assert seen["reply"] == "A call" and plan.words == "A call" and plan.reply.text == "Draft ready - Call. Create it?"


async def test_which_one_has_a_button_per_item_and_a_tap_reads_the_message_for_it(store, monkeypatch):
    ravi = store.add("send_email", {"to": "ravi@x.test", "subject": "Rent"})
    asha = store.add("send_email", {"to": "asha@x.test", "subject": "Goa"})
    items = pending.as_items([asha, ravi])
    plan = await reply_handle.for_decision(confirm.Decision("which"), items, USER, CONFIG, "yes")
    titles = [b["title"] for b in plan.reply.messages[0].buttons]
    assert titles == ["Email to asha@x.test", "Email to ravi@x.test", "Something new"]
    pick = next(r for r in store.rows if r.kind == pending.REPLY_PICK_KIND)
    assert pick.payload["message"] == "yes" and pick.payload["refs"] == [pending.ref(asha), pending.ref(ravi)]

    decided, done = [], []

    async def decide(message, recent, only, *, user_id):
        decided.append((message, [i.ref for i in only]))
        return confirm.Decision("answer", only[0].ref, "y")

    async def carry_out(config, item="", answer="y"):
        done.append(item)
        return "Sent the email to ravi@x.test.", None

    monkeypatch.setattr(reply_handle.router, "decide", decide)
    monkeypatch.setattr(reply_handle.drafts, "carry_out", carry_out)
    plan = await reply_handle.for_tap(USER, pending.ref(pick), "pb", CONFIG)
    assert decided == [("yes", [pending.ref(ravi)])] and done == [pending.ref(ravi)]
    assert plan.reply.text == "Sent the email to ravi@x.test." and plan.words == "yes"


# --- a second look before free text goes into an email (W-020) -----------------------------------
#
# Live, 10 Dec: "What should the email say?" -> "i have a acne problem what should i do with that."
# went straight into the draft as the email's text.

def _email_body(store):
    return store.add(pending.AWAITING_KIND, {
        "tool": "draft_send_email", "action": "send the email", "question": "What should the email say?",
        "request": "i want to send email to me@example.test", "needs": ["body"], "known": {"to": "me@example.test"}})


async def _answered(store, monkeypatch, seen, message="i have a acne problem what should i do with that."):
    from wi_super_root.agent.reply import second_look

    async def verdict(_message, _item, *, user_id):
        return seen

    async def no_code_answer(*_a, **_k):
        return None

    monkeypatch.setattr(second_look, "verdict", verdict)
    monkeypatch.setattr(reply_handle.clarify, "answer", no_code_answer)
    email = _email_body(store)
    decision = confirm.Decision("answer", pending.ref(email), pending.DETAILS_ANSWER, "the email")
    plan = await reply_handle.for_decision(decision, pending.as_items([email]), USER, CONFIG, message)
    return email, plan


async def test_a_question_for_wi_is_not_put_into_the_email(store, monkeypatch):
    email, plan = await _answered(store, monkeypatch, "request")
    assert plan.agent_runs and plan.reply is None and not plan.note       # the agent answers it as a new request
    assert email.status == PendingActionStatus.PENDING                     # the email keeps waiting
    assert not [r for r in store.rows if r.kind == pending.REPLY_CHECK_KIND]


async def test_unsure_free_text_gets_the_for_the_email_or_something_new_buttons(store, monkeypatch):
    _, plan = await _answered(store, monkeypatch, "unsure")
    assert plan.tool == "check"
    assert [b["title"] for b in plan.reply.messages[0].buttons] == ["For the email", "Something new"]


async def test_the_emails_text_still_goes_into_the_email(store, monkeypatch):
    _, plan = await _answered(store, monkeypatch, "content", "tell him the meeting moved to 4pm")
    assert plan.tool != "check" and "DETAILS" in plan.note            # carried on as the email's details


async def test_only_free_text_gets_the_second_look(store):
    from wi_super_root.agent.reply import second_look

    assert second_look.applies(_email_body(store))
    to_only = store.add(pending.AWAITING_KIND, {"tool": "draft_send_email", "question": "Who should it go to?",
                                                 "needs": ["to"]})
    assert not second_look.applies(to_only)
    assert not second_look.applies(_clarify(store))
