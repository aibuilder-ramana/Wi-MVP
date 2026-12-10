"""Each action tool asks for what it can't act without (agent/clarify/
email.py, calendar.py, food.py), and the request waits for the answer
(clarify/missing_details.py) - so "Send an email to my landlord" -> "What should it
say?" -> something else -> "say I'm moving out" still finishes the email.
Plus: drafts wait 15 minutes, and answers to questions asked a few turns
back still count."""
import json
import uuid
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.answers import steps
from wi_super_root.agent.clarify import calendar as calendar_clarify
from wi_super_root.agent.clarify import calendar as event_details
from wi_super_root.agent.clarify import email as email_clarify
from wi_super_root.agent.clarify import food as food_clarify
from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.reply import router as confirm
from wi_super_root.agent.tools.food import swiggy_tool as sw
from wi_super_root.agent.tools.google import calendar_tool as cal
from wi_super_root.agent.tools.google import email_tool as mail
from wi_super_root.agent.waiting import store as pending
from wi_super_root.config import get_settings

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER, "from_number": "910000000000"}}
STATE = {"messages": [HumanMessage("Send an email to my landlord")]}


@pytest.fixture
def saved(monkeypatch):
    rows = []

    async def create_pending_action(user_id, kind, payload, ttl):
        rows.append((kind, payload, ttl))
        return SimpleNamespace(id=uuid.uuid4())                  # a saved item, for its [Yes] [No] ids

    monkeypatch.setattr(missing_details, "create_pending_action", create_pending_action)
    monkeypatch.setattr(mail, "create_pending_action", create_pending_action)
    monkeypatch.setattr(cal, "create_pending_action", create_pending_action)
    return rows


# --- each tool's own rules, in its own folder --------------------------------------

async def test_an_email_with_nothing_to_say_asks_and_waits(saved):
    text, artifact = await mail.draft_send_email.coroutine(config=CONFIG, state=STATE, to="landlord@example.test")
    assert text == "What should the email say?"
    assert artifact["kind"] == missing_details.TOOL_QUESTION_KIND and artifact["text"] == text
    assert [b["title"] for b in artifact["buttons"]] == ["Never mind"] and artifact["buttons"][0]["id"].endswith(":n")
    [(kind, payload, ttl)] = saved
    assert kind == pending.AWAITING_KIND and ttl == get_settings().agent.pending_action_ttl_minutes
    assert payload == {"tool": "draft_send_email", "action": "the email to landlord@example.test", "question": text,
                       "request": "Send an email to my landlord", "needs": ["body"],
                       "known": {"to": "landlord@example.test"}, "again": False,
                       "options": []}                                                       # kept, so it isn't asked again


async def test_both_missing_are_asked_together(saved):
    text, _ = await mail.draft_send_email.coroutine(config=CONFIG, state=STATE)
    assert text == "For the email, I need:\n1. Who should the email go to?\n2. What should the email say?"


async def test_a_complete_email_drafts_and_writes_its_own_subject(saved):
    state = {"messages": [HumanMessage("email a@example.test - I'm moving out at the end of the month")]}
    text, artifact = await mail.draft_send_email.coroutine(config=CONFIG, state=state, to="a@example.test",
                                                           body="I'm moving out at the end of the month",
                                                           user_said="I'm moving out at the end of the month")
    assert artifact["kind"] == "draft" and text.startswith("Draft ready")
    [(kind, payload, _)] = saved
    assert kind == "send_email" and payload["subject"] == "I'm moving out at the end of the"    # first 8 words


async def test_an_event_without_a_time_asks_when(saved):
    text, artifact = await cal.draft_create_event.coroutine(config=CONFIG, state=STATE, summary="Call with Rahul")
    assert text == "When should it be - which day and time?" and artifact["kind"] == missing_details.TOOL_QUESTION_KIND


async def test_an_event_without_an_end_lasts_30_minutes(saved):
    state = {"messages": [HumanMessage("a call on Friday at 3pm")]}
    text, _ = await cal.draft_create_event.coroutine(config=CONFIG, state=state, summary="Call",
                                                     start_iso="2026-12-05T15:00:00+05:30", when_said="Friday at 3pm")
    [(kind, payload, _)] = saved
    assert kind == "create_event" and payload["end_iso"] == "2026-12-05T15:30:00+05:30"


async def test_food_with_nothing_named_asks_what(saved, monkeypatch):
    monkeypatch.setattr(sw, "_not_enabled", lambda config: False)
    text, artifact = await sw.search_food.coroutine(config=CONFIG, state=STATE)
    assert text == food_clarify.REQUIRED[0].ask and artifact["kind"] == missing_details.TOOL_QUESTION_KIND


async def test_content_the_user_never_wrote_is_not_accepted(saved):
    """Live: "Send an email to test@example.com" -> the agent made up a body and drafted it."""
    state = {"messages": [HumanMessage("Send an email to test@example.com")]}
    text, artifact = await mail.draft_send_email.coroutine(config=CONFIG, state=state, to="test@example.com",
                                                           body="Hi, just checking in!", user_said="just checking in")
    assert text == "What should the email say?" and artifact["kind"] == missing_details.TOOL_QUESTION_KIND


async def test_a_time_the_user_never_said_is_not_accepted(saved):
    state = {"messages": [HumanMessage("Schedule a call with Rahul")]}
    text, _ = await cal.draft_create_event.coroutine(config=CONFIG, state=state, summary="Call with Rahul",
                                                     start_iso="2026-12-05T10:00:00+05:30", when_said="tomorrow 10am")
    assert text == "When should it be - which day and time?"


def test_said_by_user_checks_their_own_recent_words():
    state = {"messages": [HumanMessage("Say that the meeting moves to 4pm on Friday")]}
    assert missing_details.said_by_user("the meeting moves to  4PM on friday.", state)
    assert not missing_details.said_by_user("the meeting is cancelled", state) and not missing_details.said_by_user("", state)


def test_each_use_case_keeps_its_rules_in_its_own_file():
    assert [d.key for d in email_clarify.REQUIRED] == ["to", "body"]
    assert [d.key for d in calendar_clarify.REQUIRED] == ["summary", "start_iso"]
    assert [d.key for d in food_clarify.REQUIRED] == ["query"]


# --- the request waits, and comes back when the details arrive -------------------

def _row(payload, kind=pending.AWAITING_KIND):
    return SimpleNamespace(id=uuid.uuid4(), kind=kind, payload=payload)


def test_a_waiting_request_is_answered_by_details_or_dropped():
    row = _row({"action": "the email to your landlord", "question": "What should the email say?",
                "request": "Send an email to my landlord"})
    assert [code for code, _ in pending.answers_for(row)] == [pending.DETAILS_ANSWER, "n"]
    assert pending.DETAILS_ANSWER != "d"            # "d" already means "show details" for a suggested reminder
    assert pending.describe(row) == ('Wi asked for details before the email to your landlord: "What should the email '
                                     'say?" (their request: "Send an email to my landlord")')
    assert pending.label_for(pending.AWAITING_KIND) == "request waiting for details"
    with_known = _row({"action": "the email", "question": "What should it say?", "request": "email test@example.com",
                       "known": {"to": "test@example.com"}})
    assert pending.describe(with_known).endswith("; already given - to: test@example.com)")


async def test_details_after_something_else_still_answer_it(monkeypatch):
    row = _row({"action": "the email to your landlord", "question": "What should the email say?",
                "request": "Send an email to my landlord"})
    items = pending.as_items([row])

    class Model:
        def complete(self, *a, **k):
            return json.dumps({"decision": "answer", "item": items[0].ref, "answer": pending.DETAILS_ANSWER,
                               "words": "say I'm moving out"})

    monkeypatch.setattr(confirm, "fast_client", lambda usage: Model())
    decision = await confirm.decide("say I'm moving out at the end of the month", [], items, user_id=USER)
    assert (decision.decision, decision.answer) == ("answer", pending.DETAILS_ANSWER)
    assert decision.note().startswith(f"[Pending-action classifier: DETAILS item={items[0].ref}")
    assert "the email to your landlord" in decision.note() and "Carry that request on" in decision.note()


async def test_the_tool_recalls_what_was_already_given_and_finishes_the_request(saved, monkeypatch):
    """Live: the recipient given at the start was lost by the time the content came."""
    finished = []

    async def recall(user_id, tool):
        return {"to": "test@example.com"} if tool == "draft_send_email" else {}

    async def done(user_id, tool):
        finished.append(tool)

    monkeypatch.setattr(missing_details, "recall", recall)
    monkeypatch.setattr(missing_details, "done", done)
    state = {"messages": [HumanMessage("Say that the meeting moves to 4pm on Friday")]}
    text, artifact = await mail.draft_send_email.coroutine(config=CONFIG, state=state, body="The meeting moves to 4pm",
                                                           user_said="the meeting moves to 4pm on Friday")
    assert artifact["kind"] == "draft" and "To: test@example.com" in text
    assert finished == ["draft_send_email"]


def test_one_question_per_message_a_tool_asked_so_the_agent_doesnt_ask_again():
    tool_asked = ToolMessage("q", tool_call_id="t1", name="draft_send_email",
                             artifact={"kind": missing_details.TOOL_QUESTION_KIND, "text": "What should the email say?"})
    agent_asked = AIMessage("Could you tell me what to say in the email?")
    reply = graph_module.reply_from_result({"messages": [HumanMessage("email my landlord"), tool_asked, agent_asked]})
    assert [m.text for m in reply.messages] == ["What should the email say?"]


def test_a_tools_question_goes_out_exactly_as_written():
    asked = ToolMessage("q", tool_call_id="t", name="draft_send_email",
                        artifact={"kind": missing_details.TOOL_QUESTION_KIND, "text": "What should the email say?"})
    reply = graph_module.reply_from_result({"messages": [HumanMessage("email my landlord"), asked]})
    assert reply.text == "What should the email say?"


def test_drafts_and_questions_wait_15_minutes_not_an_hour():
    assert get_settings().agent.__class__().pending_action_ttl_minutes == 15


# --- the answer flow, step by step (answers/steps/) -----------------------------

def test_the_answer_steps_run_in_their_numbered_order():
    assert [type(s).__name__ for s in steps.ANSWER_PIPELINE] == [
        "AlreadyAsked", "Clarify", "Score", "FollowUp", "WriteAnswer", "PlanOffer"]


# --- live 2026-12-04: "Just suggest" on interview questions became an email's content ---

@pytest.mark.parametrize("tap", list(__import__("wi_super_root.agent.answers.plan", fromlist=["x"]).TAP_MESSAGES.values()))
async def test_a_button_tap_never_answers_an_older_waiting_item(tap, monkeypatch):
    called = []

    async def waiting(user_id):
        called.append(user_id)
        return []

    monkeypatch.setattr(graph_module.pending, "candidates", waiting)
    decision, items = await graph_module._route(object(), USER, tap)
    assert decision == confirm.NEW and items == [] and called == []          # the waiting items aren't even consulted


def test_a_tapped_message_is_never_content():
    state = {"messages": [HumanMessage("Send an email to test@example.com"), HumanMessage("i want to prepare for lld"),
                          HumanMessage("Just suggest - go ahead and assume the rest.")]}
    assert not missing_details.said_by_user("Just suggest - go ahead and assume the rest", state)
    assert not missing_details.said_by_user("assume the rest", state)
    assert missing_details.said_by_user("prepare for lld", state)          # their own typed words still count


def test_the_classifier_is_told_a_reply_belongs_to_the_latest_question():
    assert "belongs to that question, not to an older waiting item" in confirm._PROMPT


async def test_a_question_with_likely_answers_offers_them_as_buttons(saved):
    _, artifact = await missing_details.ask(uuid.uuid4(), event_details.TOOL, "the event", event_details.REQUIRED[:1], STATE)
    assert [b["title"] for b in artifact["buttons"]] == ["A call", "A meeting", "Never mind"]
    assert [b["id"][-2:] for b in artifact["buttons"][:2]] == ["oa", "ob"]
    _, two = await missing_details.ask(uuid.uuid4(), event_details.TOOL, "the event", event_details.REQUIRED, STATE)
    assert [b["title"] for b in two["buttons"]] == ["Never mind"]                  # two things asked: no options
