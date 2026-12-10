"""The reply router (agent/reply/router.py) and what it sees of each
waiting item (waiting/store.py) - pure, no database. The store against a
real Postgres is in test_pending_actions_db.py; what happens after each
decision is test_reply_handle.py."""
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from wi_common.db.models import PendingAgentAction
from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.agent.reply import router
from wi_super_root.agent.waiting import store as pa


def _action(kind, payload=None):
    return PendingAgentAction(id=uuid.uuid4(), kind=kind, payload=payload or {},
                              expires_at=datetime.now(UTC) + timedelta(minutes=30))


EMAIL = pa.Item("aaaa1111", "an email to ravi@x.test with subject 'Rent'", pa.YES_NO)
EVENT = pa.Item("bbbb2222", "a calendar event 'Standup' from 9 to 10", pa.YES_NO)
SCOPE = pa.Item("cccc3333", "reminder question: Cancel just this one or all future?",
                (("1", "just this one"), ("2", "all future ones"), ("n", "never mind, keep it")))
QUESTIONS = pa.Item("dddd4444", "clarifying questions about \"prepare for lld\"",
                    ((pa.DETAILS_ANSWER, "answers"), (pa.JUST_SUGGEST_ANSWER, "just suggest"), ("n", "never mind")))


def _raw(decision, item="", answer="", request="", rest="", reply=""):
    return json.dumps({"decision": decision, "item": item, "answer": answer, "request": request, "rest": rest,
                       "reply": reply})


# --- the verdict, checked against what is actually waiting ----------------------

def test_a_yes_names_its_item_and_answer():
    assert router.parse(_raw("answer", "aaaa1111", "y"), [EMAIL, EVENT]) == router.Decision("answer", "aaaa1111", "y")
    assert router.parse(_raw("answer", "BBBB2222", "n"), [EMAIL, EVENT]) == router.Decision("answer", "bbbb2222", "n")
    assert router.parse(_raw("answer", "cccc3333", "2"), [SCOPE]).answer == "2"


def test_answers_to_questions_carry_the_complete_request_and_any_new_request():
    decision = router.parse(_raw("answer", "dddd4444", "g", request="Prepare for an LLD interview, backend, 2 weeks",
                                 rest="what's on tomorrow?"), [QUESTIONS])
    assert decision.request == "Prepare for an LLD interview, backend, 2 weeks" and decision.rest == "what's on tomorrow?"


def test_an_item_or_answer_that_isnt_waiting_is_never_acted_on():
    assert router.parse(_raw("answer", "zzzz9999", "y"), [EMAIL]).decision == "which"
    assert router.parse(_raw("answer", "cccc3333", "y"), [SCOPE]).decision == "which"   # "y" isn't one of its answers
    assert router.parse(_raw("modify", "zzzz9999"), [EMAIL]) == router.NEW
    assert router.parse(_raw("made up"), [EMAIL]) == router.NEW
    assert router.parse(_raw("which"), []) == router.NEW                                 # nothing to choose from


def test_thanks_rubbish_and_new():
    assert router.parse(_raw("ack", reply="You're welcome!"), [EMAIL]) == router.Decision("ack", reply="You're welcome!")
    assert len(router.parse(_raw("ack", reply="x" * 500), []).reply) == router.ACK_MAX_CHARS
    assert router.parse(_raw("rubbish"), []).decision == "rubbish"
    assert router.parse(_raw("new"), [EMAIL]) == router.NEW
    assert router.parse(_raw("modify", "aaaa1111"), [EMAIL]) == router.Decision("modify", "aaaa1111")


def test_only_a_tools_missing_details_still_go_to_the_agent_with_a_note():
    details = router.Decision("answer", "eeee5555", pa.DETAILS_ANSWER, "the email to your landlord")
    assert details.note().startswith("[Pending-action classifier: DETAILS item=eeee5555")
    assert router.Decision("answer", "aaaa1111", "y").note() is None                    # carried out in code


def test_which_one_names_every_waiting_item():
    assert router.which_one([EMAIL, EVENT]) == f"Which one do you mean?\n- {EMAIL.text}\n- {EVENT.text}"


async def test_every_message_is_read_even_with_nothing_waiting(monkeypatch):
    seen = {}

    class Client:
        def complete(self, system, prompt, *_a):
            seen["prompt"] = prompt
            return _raw("ack", reply="Hi! What can I help with?")

    monkeypatch.setattr(router, "fast_client", lambda usage: Client())
    decision = await router.decide("hi", [], [], user_id=uuid.uuid4())
    assert decision == router.Decision("ack", reply="Hi! What can I help with?")
    assert "(nothing is waiting)" in seen["prompt"]


async def test_a_failure_is_never_a_yes(monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("down")

    monkeypatch.setattr(router, "fast_client", broken)
    assert await router.decide("yes", [], [EMAIL], user_id=uuid.uuid4()) == router.NEW


async def test_the_model_sees_every_item_its_answers_and_the_last_turns(monkeypatch):
    seen = {}

    class Client:
        def complete(self, system, prompt, *_a):
            seen["prompt"] = prompt
            return _raw("new")

    monkeypatch.setattr(router, "fast_client", lambda usage: Client())
    recent = [Exchange("wi", "Here's the draft to Ravi. Send it?"), Exchange("user", "hmm")]
    await router.decide("yes", recent, [EMAIL, SCOPE], user_id=uuid.uuid4())
    prompt = seen["prompt"]
    assert "item aaaa1111: an email to ravi@x.test" in prompt and '"2" = all future ones' in prompt
    assert "Wi: Here's the draft to Ravi. Send it?" in prompt and prompt.endswith("new message: yes")


def test_the_rules_that_keep_it_safe_are_in_the_prompt():
    for rule in ("prefer the newest item that is not parked", "is \"ack\", not an answer",
                 "Never pick an answer code that isn't listed", "A short word in another language"):
        assert rule in router._PROMPT


# --- what each item is, and what its answers mean ---------------------------------

def test_reminder_questions_offer_their_own_answers():
    assert pa.answers_for(_action("send_email")) == pa.YES_NO
    assert [c for c, _ in pa.answers_for(_action("nudge_cancel", {"awaiting_scope": True}))] == ["1", "2", "n"]
    assert [c for c, _ in pa.answers_for(_action("nudge_modify_series"))] == ["1", "2", "n"]
    assert [c for c, _ in pa.answers_for(_action("nudge_pending_create", {"awaiting": "which_day"}))] == ["1", "2", "n"]
    assert [c for c, _ in pa.answers_for(_action("nudge_deadline_suggestion"))] == ["y", "n", "d", "s", "1", "2"]
    assert pa.answers_for(_action("nudge_pending_create", {"awaiting": "timezone"})) == ()   # a time zone, not a yes/no
    zones = {"awaiting": "timezone", "extra": {"zones": ["America/New_York", "America/Chicago", "America/Los_Angeles"]}}
    assert pa.answers_for(_action("nudge_pending_create", zones)) == (
        ("1", "time zone America/New_York"), ("2", "time zone America/Chicago"), ("3", "time zone America/Los_Angeles"))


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


# --- the step before the agent (graph._route) ---------------------------------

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
        return router.Decision("answer", items[0].ref, "y")

    monkeypatch.setattr(graph_module.pending, "candidates", waiting)
    monkeypatch.setattr(graph_module.memory_context, "load_thread", thread)
    monkeypatch.setattr(graph_module.router, "decide", decide)
    decision, items = await graph_module._route(object(), uuid.uuid4(), "yes")
    assert decision == router.Decision("answer", pa.ref(action), "y") and [i.ref for i in items] == [pa.ref(action)]
    assert seen == {"message": "yes", "items": [pa.ref(action)],
                    "recent": ["email ravi", "Draft ready. Send it?", "hmm", "Take your time."]}


async def test_a_failed_read_is_never_a_yes(monkeypatch):
    from wi_super_root.agent import graph as graph_module

    async def broken(_user_id):
        raise RuntimeError("db down")

    monkeypatch.setattr(graph_module.pending, "candidates", broken)
    assert await graph_module._route(object(), uuid.uuid4(), "yes") == (router.NEW, [])


# --- one message answering several items ------------------------------------------

def _many(*answers, decision="answer", rest="", words="yes"):
    return json.dumps({"decision": decision, "rest": rest, "reply": "",
                       "answers": [{"item": i, "answer": a, "words": words, "request": r} for i, a, r in answers]})


def test_one_message_can_answer_several_items_in_order():
    decision = router.parse(_many(("aaaa1111", "y", ""), ("cccc3333", "2", ""), rest="what's on tomorrow?"),
                            [EMAIL, EVENT, SCOPE])
    assert (decision.item, decision.answer, decision.rest) == ("aaaa1111", "y", "what's on tomorrow?")
    assert [(d.item, d.answer) for d in decision.more] == [("cccc3333", "2")]


def test_the_same_item_twice_counts_once():
    decision = router.parse(_many(("aaaa1111", "y", ""), ("aaaa1111", "n", "")), [EMAIL, EVENT])
    assert (decision.item, decision.answer, decision.more) == ("aaaa1111", "y", ())


@pytest.mark.parametrize("second", [("cccc3333", "y", ""), ("zzzz9999", "y", "")])
def test_if_any_part_cant_be_placed_nothing_is_carried_out(second):
    """An answer code the item doesn't take, or an item that isn't waiting:
    "which one?" rather than doing half of it."""
    assert router.parse(_many(("aaaa1111", "y", ""), second), [EMAIL, SCOPE]) == router.Decision("which")


def test_an_answer_with_no_items_is_which():
    assert router.parse(_many(), [EMAIL]) == router.Decision("which")
    assert router.parse(_many(), []) == router.NEW


def test_details_for_a_second_item_carry_what_was_waiting():
    details = pa.Item("eeee5555", "the email to your landlord", ((pa.DETAILS_ANSWER, "details"), ("n", "drop")))
    decision = router._with_context(router.parse(_many(("aaaa1111", "y", ""), ("eeee5555", "g", "")), [EMAIL, details]),
                                    [EMAIL, details])
    assert decision.more[0].context == "the email to your landlord" and decision.more[0].note()


# --- "show it again", and one more try when the model names something not waiting -------------

def test_repeat_names_the_item_or_leaves_it_to_the_newest():
    assert router.parse(_many(("aaaa1111", "", ""), decision="repeat"), [EMAIL, EVENT]) == router.Decision("repeat", "aaaa1111")
    assert router.parse(_many(decision="repeat"), [EMAIL]) == router.Decision("repeat")
    assert router.parse(_many(("zzzz9999", "", ""), decision="repeat"), [EMAIL]) == router.Decision("repeat")


def test_checked_says_what_was_wrong():
    assert router.checked(_many(("zzzz9999", "y", "")), [EMAIL])[1] == 'item "zzzz9999" is not waiting'
    assert "does not take the answer '2'" in router.checked(_many(("aaaa1111", "2", "")), [EMAIL])[1]
    assert router.checked(_many(("aaaa1111", "y", "")), [EMAIL])[1] == ""


@pytest.mark.parametrize(("second", "expected"), [
    (("aaaa1111", "y", ""), router.Decision("answer", "aaaa1111", "y")),       # fixed on the second try
    (("aaaa1111", "2", ""), router.Decision("which")),                         # still wrong: ask, never guess
])
async def test_a_reply_naming_something_not_waiting_gets_one_more_try(monkeypatch, second, expected):
    replies = [_many(("zzzz9999", "y", "")), _many(second)]
    prompts = []

    async def acomplete(client, system, prompt, max_tokens, response_format, temperature):
        prompts.append(prompt)
        return replies.pop(0)

    monkeypatch.setattr(router, "acomplete", acomplete)
    monkeypatch.setattr(router, "fast_client", lambda usage: object())
    decision = await router.decide("yes", [], [EMAIL], user_id=uuid.uuid4())
    assert decision == expected and len(prompts) == 2                          # exactly one retry
    assert 'item "zzzz9999" is not waiting' in prompts[1] and "not valid" not in prompts[0]


# --- the answer's own words (live 2026-12-07: a new request taken as a yes) ---------------------------

PLAN_OFFER = router.Item("ffff0000", "the offer to make a plan", (("m", "make it a plan"), ("n", "no thanks")))


def test_an_answer_made_only_of_the_new_request_is_dropped_and_the_message_is_new():
    said = "reminde me on 7:25 ist to call mom"
    raw = _many(("ffff0000", "m", ""), rest=said, words=said)
    assert router.checked(raw, [PLAN_OFFER], said) == (router.NEW, "")
    assert router.parse(raw, [PLAN_OFFER]).answer == "m"                     # without the message: no check (old callers)


def test_an_answer_with_its_own_words_keeps_the_new_request_beside_it():
    said = "yes make it a plan. and remind me at 7:25 to call mom"
    decision = router.parse(_many(("ffff0000", "m", ""), rest="remind me at 7:25 to call mom", words="yes make it a plan"),
                            [PLAN_OFFER], said)
    assert (decision.answer, decision.rest) == ("m", "remind me at 7:25 to call mom")


def test_words_not_in_the_message_get_one_more_try_and_small_slips_are_fine():
    problem = router.checked(_many(("aaaa1111", "y", ""), words="go ahead and send"), [EMAIL], "yes")[1]
    assert problem == "the words for item aaaa1111 are not in the message"
    slip = router.parse(_many(("aaaa1111", "y", ""), words="yes, send it"), [EMAIL], "Yes  send it!!")
    assert slip.answer == "y"
    fixed_typo = router.parse(_many(("aaaa1111", "y", ""), words="yes send it now"), [EMAIL], "yes send it nwo")
    assert fixed_typo.answer == "y"                                          # 3 of 4 words: enough


# --- answer or new? Wi asks ----------------------------------------------------------------------

def test_check_names_a_waiting_item_and_an_answer_it_takes_else_the_message_is_new():
    raw = _many(("eeee5555", "g", ""), decision="check")
    details = router.Item("eeee5555", "details for the email", (("g", "the details"), ("n", "never mind")))
    assert router.parse(raw, [details], "i want to prepare for ias exam") == router.Decision("check", "eeee5555", "g")
    assert router.parse(raw, [EMAIL], "x") == router.NEW                    # "g" isn't one of its answers
    assert router.parse(_many(("zzzz9999", "y", ""), decision="check"), [EMAIL], "x") == router.NEW
