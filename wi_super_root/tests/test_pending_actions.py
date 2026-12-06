"""The one yes/no step (agent/tools/approvals/confirm.py) and what it sees of
each waiting item (pending.py) - pure, no database. The store against a
real Postgres is in test_pending_actions_db.py."""
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from wi_common.db.models import PendingAgentAction
from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.agent.tools.approvals import confirm
from wi_super_root.agent.tools.approvals import pending as pa


def _action(kind, payload=None):
    return PendingAgentAction(id=uuid.uuid4(), kind=kind, payload=payload or {},
                              expires_at=datetime.now(UTC) + timedelta(minutes=30))


EMAIL = pa.Item("aaaa1111", "an email to ravi@x.test with subject 'Rent'", pa.YES_NO)
EVENT = pa.Item("bbbb2222", "a calendar event 'Standup' from 9 to 10", pa.YES_NO)
SCOPE = pa.Item("cccc3333", "reminder question: Cancel just this one or all future?",
                (("1", "just this one"), ("2", "all future ones"), ("n", "never mind, keep it")))


def _raw(decision, item="", answer=""):
    return json.dumps({"decision": decision, "item": item, "answer": answer})


# --- the verdict, checked against what is actually waiting ----------------------

def test_a_yes_to_an_item_is_a_confirm_note_naming_it():
    decision = confirm.parse(_raw("answer", "aaaa1111", "y"), [EMAIL, EVENT])
    assert decision == confirm.Decision("answer", "aaaa1111", "y")
    assert decision.note() == "[Pending-action classifier: CONFIRM item=aaaa1111]"
    assert confirm.parse(_raw("answer", "BBBB2222", "n"), [EMAIL, EVENT]).note() == \
        "[Pending-action classifier: CANCEL item=bbbb2222]"


def test_a_choice_is_an_answer_note_with_its_code():
    decision = confirm.parse(_raw("answer", "cccc3333", "2"), [SCOPE])
    assert decision.note() == "[Pending-action classifier: ANSWER 2 item=cccc3333]"


def test_an_item_or_answer_that_isnt_waiting_is_never_acted_on():
    assert confirm.parse(_raw("answer", "zzzz9999", "y"), [EMAIL]).decision == "ask"
    assert confirm.parse(_raw("answer", "cccc3333", "y"), [SCOPE]).decision == "ask"   # "y" isn't one of its answers
    assert confirm.parse(_raw("modify", "zzzz9999"), [EMAIL]) == confirm.UNRELATED
    assert confirm.parse(_raw("made up"), [EMAIL]) == confirm.UNRELATED


def test_ask_and_modify_and_unrelated():
    assert confirm.parse(_raw("ask"), [EMAIL, EVENT]).note() is None              # code asks which one
    assert confirm.which_one([EMAIL, EVENT]) == f"Which one do you mean?\n- {EMAIL.text}\n- {EVENT.text}"
    assert confirm.parse(_raw("modify", "aaaa1111"), [EMAIL]).note() is None      # the agent re-drafts it
    assert confirm.parse(_raw("unrelated"), [EMAIL]).note() is None


async def test_nothing_waiting_means_no_model_call(monkeypatch):
    def no_model(*_a, **_k):
        raise AssertionError("no call when nothing is waiting")

    monkeypatch.setattr(confirm, "fast_client", no_model)
    assert await confirm.decide("yes", [], [], user_id=uuid.uuid4()) == confirm.UNRELATED


async def test_a_failure_is_never_a_yes(monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("down")

    monkeypatch.setattr(confirm, "fast_client", broken)
    assert await confirm.decide("yes", [], [EMAIL], user_id=uuid.uuid4()) == confirm.UNRELATED


async def test_the_model_sees_every_item_its_answers_and_the_last_turns(monkeypatch):
    seen = {}

    class Client:
        def complete(self, system, prompt, *_a):
            seen["prompt"] = prompt
            return _raw("unrelated")

    monkeypatch.setattr(confirm, "fast_client", lambda usage: Client())
    recent = [Exchange("wi", "Here's the draft to Ravi. Send it?"), Exchange("user", "hmm")]
    await confirm.decide("yes", recent, [EMAIL, SCOPE], user_id=uuid.uuid4())
    prompt = seen["prompt"]
    assert "item aaaa1111: an email to ravi@x.test" in prompt and '"2" = all future ones' in prompt
    assert "Wi: Here's the draft to Ravi. Send it?" in prompt and prompt.endswith("new message: yes")


# --- what each item is, and what its answers mean ---------------------------------

def test_reminder_questions_offer_their_own_answers():
    assert pa.answers_for(_action("send_email")) == pa.YES_NO
    assert [c for c, _ in pa.answers_for(_action("nudge_cancel", {"awaiting_scope": True}))] == ["1", "2", "n"]
    assert [c for c, _ in pa.answers_for(_action("nudge_modify_series"))] == ["1", "2", "n"]
    assert [c for c, _ in pa.answers_for(_action("nudge_pending_create", {"awaiting": "which_day"}))] == ["1", "2", "n"]
    assert [c for c, _ in pa.answers_for(_action("nudge_deadline_suggestion"))] == ["y", "n", "d", "s", "1", "2"]
    assert pa.answers_for(_action("nudge_pending_create", {"awaiting": "timezone"})) == ()   # a time zone, not a yes/no


@pytest.mark.parametrize(("kind", "payload", "expected"), [
    ("send_email", {"to": "a@x.test", "subject": "Hi"}, "an email to a@x.test with subject 'Hi'"),
    ("send_email", {"to": "a@x.test", "thread_id": "t1", "replying_to": "Ravi"}, "a reply to Ravi, sent to a@x.test"),
    ("respond_event", {"response": "accepted", "summary": "Sync", "start_iso": "9am"}, "to accept the invite 'Sync' at 9am"),
    ("place_food_order", {"restaurant_name": "Meghana", "to_pay": "₹420"}, "a food order from Meghana totalling ₹420"),
    ("delete_event", {"summary": "Gym", "start_iso": "a"}, "deleting the calendar event 'Gym' at a"),
    ("forget_memory", {"summary": "Vegetarian"}, "to forget what Wi remembers: Vegetarian"),
    ("nudge_cancel", {"question": "Cancel \"gym\"?"}, "reminder question: Cancel \"gym\"?"),
    ("nudge_deadline_suggestion", {"question": "Remind you about the rent?"}, "suggested reminder: Remind you about the rent?"),
])
def test_each_item_is_described(kind, payload, expected):
    assert pa.describe(_action(kind, payload)) == expected


def test_an_item_is_found_by_its_short_id_only_among_what_is_waiting():
    first, second = _action("send_email"), _action("create_event")
    assert pa.find([first, second], pa.ref(second)) is second
    assert pa.find([first, second], f"#{pa.ref(first).upper()}") is first
    assert pa.find([first], pa.ref(second)) is None and pa.find([first], "") is None
    listed = pa.which_one([first, second], "confirm")
    assert f"(item {pa.ref(first)})" in listed and f"(item {pa.ref(second)})" in listed


# --- the step before the agent (graph._decide_waiting) ---------------------------

async def test_nothing_waiting_means_no_thread_read_and_no_model_call(monkeypatch):
    from wi_super_root.agent import graph as graph_module

    async def nothing(_user_id):
        return []

    async def must_not(*_a, **_k):
        raise AssertionError("not needed when nothing is waiting")

    monkeypatch.setattr(graph_module.pending, "waiting", nothing)
    monkeypatch.setattr(graph_module.memory_context, "load_thread", must_not)
    monkeypatch.setattr(graph_module.waiting_answer, "decide", must_not)
    assert await graph_module._decide_waiting(object(), uuid.uuid4(), "yes") == confirm.UNRELATED


async def test_the_step_sees_the_waiting_items_and_the_last_two_turns(monkeypatch):
    from langchain_core.messages import AIMessage, HumanMessage

    from wi_super_root.agent import graph as graph_module

    action = _action("send_email", {"to": "ravi@x.test", "subject": "Rent"})
    seen = {}

    async def waiting(_user_id):
        return [action]

    async def thread(_graph, _thread_id):
        return [HumanMessage("first"), AIMessage("one"), HumanMessage("email ravi"), AIMessage("Draft ready. Send it?"),
                HumanMessage("hmm"), AIMessage("Take your time.")]

    async def decide(message, recent, items, *, user_id):
        seen.update(message=message, recent=[e.text for e in recent], items=[i.ref for i in items])
        return confirm.Decision("answer", items[0].ref, "y")

    monkeypatch.setattr(graph_module.pending, "waiting", waiting)
    monkeypatch.setattr(graph_module.memory_context, "load_thread", thread)
    monkeypatch.setattr(graph_module.waiting_answer, "decide", decide)
    decision = await graph_module._decide_waiting(object(), uuid.uuid4(), "yes")
    assert decision.note() == f"[Pending-action classifier: CONFIRM item={pa.ref(action)}]"
    assert seen == {"message": "yes", "items": [pa.ref(action)],
                    "recent": ["email ravi", "Draft ready. Send it?", "hmm", "Take your time."]}


async def test_a_failed_read_is_never_a_yes(monkeypatch):
    from wi_super_root.agent import graph as graph_module

    async def broken(_user_id):
        raise RuntimeError("db down")

    monkeypatch.setattr(graph_module.pending, "waiting", broken)
    assert await graph_module._decide_waiting(object(), uuid.uuid4(), "yes") == confirm.UNRELATED
