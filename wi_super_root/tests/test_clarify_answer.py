"""A tool's missing details answered in code (agent/clarify/): "Send an email
to my landlord" -> "What should it say?" -> "say the rent will be late" is
filled (one narrow call, stubbed here) and drafted with Yes / No without the
agent - unless something only the agent can do is left (an address to look
up, a food search), and a detail the user never wrote is never used."""
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from wi_super_root.agent import clarify
from wi_super_root.agent.clarify import calendar as calendar_clarify
from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.reply import handle
from wi_super_root.agent.reply.router import Decision
from wi_super_root.agent.tools.google import calendar_tool as cal
from wi_super_root.agent.tools.google import email_tool as mail
from wi_super_root.agent.waiting import drafts
from wi_super_root.agent.waiting import store as pending

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER, "from_number": "910000000000"}}
ZONE = "Asia/Kolkata"
EMAIL = {"tool": "draft_send_email", "action": "the email to landlord@example.test", "question": "What should the email say?",
         "request": "Send an email to my landlord", "needs": ["body"], "known": {"to": "landlord@example.test"}}
EVENT = {"tool": "draft_create_event", "action": "the calendar event 'Call with Ravi'",
         "question": "When should it be - which day and time?", "request": "Put a call with Ravi on my calendar",
         "needs": ["start_iso"], "known": {"summary": "Call with Ravi"}}


@pytest.fixture
def world(monkeypatch):
    """The fill call's answer (set per test), and what got saved."""
    state = {"filled": {}, "saved": [], "fills": 0}

    async def fill(user_id, system, prompt, fields):
        state["fills"] += 1
        if state["filled"] is None:
            return None
        return {f: state["filled"].get(f, "") for f in fields}

    async def create_pending_action(user_id, kind, payload, ttl):
        state["saved"].append((kind, payload))
        return SimpleNamespace(id=uuid.uuid4())

    async def resolve_timezone(user_id, phone):
        return ZONE, "user"

    monkeypatch.setattr(missing_details, "fill", fill)
    for module in (missing_details, mail, cal):
        monkeypatch.setattr(module, "create_pending_action", create_pending_action)
    monkeypatch.setattr(calendar_clarify, "resolve_timezone", resolve_timezone)
    return state


async def test_an_email_answer_is_drafted_in_code_with_yes_no(world):
    world["filled"] = {"to": "landlord@example.test", "user_said": "the rent will be late",
                       "body": "Hi, the rent will be a few days late this month.", "subject": "Rent this month"}
    text, artifact = await clarify.answer(USER, EMAIL, "say the rent will be late", CONFIG)
    assert text.startswith("Draft ready - To: landlord@example.test, Subject: Rent this month")
    assert artifact["kind"] == drafts.DRAFT_ARTIFACT_KIND and [b["title"] for b in artifact["buttons"]] == ["Yes", "No"]
    [(kind, payload)] = world["saved"]
    assert kind == "send_email" and payload["body"] == "Hi, the rent will be a few days late this month."


async def test_content_the_user_never_wrote_is_asked_once_more_then_left_to_the_agent(world):
    world["filled"] = {"to": "landlord@example.test", "user_said": "I am moving out", "body": "I am moving out."}
    text, artifact = await clarify.answer(USER, EMAIL, "hmm let me think", CONFIG)
    assert text == "What should the email say?" and artifact["kind"] == missing_details.TOOL_QUESTION_KIND
    [(kind, payload)] = world["saved"]
    assert kind == pending.AWAITING_KIND and payload["again"] is True
    assert payload["known"] == {"to": "landlord@example.test"} and payload["request"] == EMAIL["request"]
    # Asked twice already: the agent takes it from here.
    assert await clarify.answer(USER, {**EMAIL, "again": True}, "hmm", CONFIG) is None


async def test_a_recipient_named_but_not_an_address_goes_to_the_agent_to_look_up(world):
    world["filled"] = {"to": "my landlord", "user_said": "the rent will be late", "body": "The rent will be late."}
    assert await clarify.answer(USER, {**EMAIL, "known": {}}, "my landlord, say the rent will be late", CONFIG) is None
    assert world["saved"] == []


def test_only_real_email_addresses_count_as_a_recipient():
    assert clarify.email.is_address("landlord@example.test")
    assert clarify.email.is_address("Ravi <ravi@example.test>, priya@example.test")
    assert not clarify.email.is_address("my landlord") and not clarify.email.is_address("ravi@") \
        and not clarify.email.is_address("")


async def test_an_event_time_is_read_in_the_users_zone_and_drafted(world):
    tomorrow = (datetime.now(ZoneInfo(ZONE)) + timedelta(days=1)).date()
    world["filled"] = {"summary": "Call with Ravi", "when_said": "tomorrow at 3pm", "start_local": f"{tomorrow}T15:00"}
    text, artifact = await clarify.answer(USER, EVENT, "tomorrow at 3pm", CONFIG)
    assert artifact["kind"] == drafts.DRAFT_ARTIFACT_KIND
    [(kind, payload)] = world["saved"]
    assert kind == "create_event"
    assert payload["start_iso"] == f"{tomorrow}T15:00:00+05:30" and payload["end_iso"] == f"{tomorrow}T15:30:00+05:30"
    assert payload["summary"] == "Call with Ravi"


async def test_a_time_in_the_past_goes_to_the_agent(world):
    yesterday = (datetime.now(ZoneInfo(ZONE)) - timedelta(days=1)).date()
    world["filled"] = {"summary": "Call with Ravi", "when_said": "yesterday at 3pm", "start_local": f"{yesterday}T15:00"}
    assert await clarify.answer(USER, EVENT, "yesterday at 3pm", CONFIG) is None
    assert world["saved"] == []


async def test_a_time_the_user_never_wrote_is_asked_again(world):
    world["filled"] = {"summary": "Call with Ravi", "when_said": "friday at 5", "start_local": "2099-01-02T17:00"}
    text, _ = await clarify.answer(USER, EVENT, "whenever works", CONFIG)
    assert text == "When should it be - which day and time?"
    [(kind, payload)] = world["saved"]
    assert kind == pending.AWAITING_KIND and payload["again"] is True and payload["known"]["summary"] == "Call with Ravi"


def test_a_start_that_isnt_a_real_time_is_none():
    zone, now = ZoneInfo(ZONE), datetime.now(ZoneInfo(ZONE))
    assert calendar_clarify.start_time("tomorrow 3pm", zone, now) is None
    assert calendar_clarify.start_time("2099-01-02T17:00", zone, now).utcoffset() == timedelta(hours=5, minutes=30)


async def test_food_a_failed_fill_and_an_empty_answer_go_to_the_agent(world):
    food = {"tool": "search_food", "action": "your food order", "question": "What would you like?", "request": "order food"}
    assert await clarify.answer(USER, food, "biryani", CONFIG) is None          # the search's results need the agent
    world["filled"] = None
    assert await clarify.answer(USER, EMAIL, "say the rent will be late", CONFIG) is None
    world["filled"] = {"to": "landlord@example.test"}
    assert await clarify.answer(USER, EMAIL, "   ", CONFIG) is None
    assert world["fills"] == 1


async def test_the_reply_handler_shows_the_draft_or_hands_the_agent_a_note(monkeypatch):
    item = SimpleNamespace(id=uuid.uuid4(), kind=pending.AWAITING_KIND, payload=EMAIL, user_id=USER)
    finished = {"reply": ("Draft ready - To: landlord@example.test", {"kind": "draft", "text": "Draft ready", "buttons": []})}

    async def answer(user_id, payload, reply, config):
        assert reply == "say the rent will be late"
        return finished["reply"]

    async def find(user_id, ref):
        return item

    monkeypatch.setattr(clarify, "answer", answer)
    monkeypatch.setattr(handle.open_items, "find", find)
    decision = Decision("answer", pending.ref(item), pending.DETAILS_ANSWER, "the email", "Send an email to my landlord saying the rent will be late")
    plan = await handle.for_decision(decision, [], USER, CONFIG, "say the rent will be late")
    assert plan.reply is not None and plan.reply.text == "Draft ready" and plan.tool == "draft_send_email"
    finished["reply"] = None
    plan = await handle.for_decision(decision, [], USER, CONFIG, "say the rent will be late")
    assert plan.reply is None and plan.note.startswith("[Pending-action classifier: DETAILS")
