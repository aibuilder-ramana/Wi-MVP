"""Flag protection for Nudges. The promise being tested: with
FEATURE_NUDGES_PLUMBING_ENABLED off (the default) the webhook, pipeline and
agent behave exactly as they did before Nudges existed - for everyone - and
with it on, only an allowlisted number is given the reminder tool and prompt.
"""
import hashlib
import threading
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage

from wi_common.config import FeatureFlags, get_settings
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent import system_prompt as soul
from wi_super_root.agent.reply import router as classifier
from wi_super_root.agent.tools import ALL_TOOLS, BASE_TOOLS, REMINDER_TOOLS
from wi_super_root.agent.waiting import store as pending
from wi_super_root.whatsapp import inbound
from wi_super_root.whatsapp import turns as pipeline
from wi_super_root.whatsapp import webhook as hook
from wi_super_root.whatsapp.reply import AgentReply

# SHA-256 of the prompt and the tool list the dark (nudges-off) agent is
# pinned to. If one of these changes the dark path is no longer
# byte-identical to this baseline - that must be a deliberate decision,
# confirmed by updating the pinned value here (as happened 2026-11-01,
# when career_context/connect_linkedin became permanent, unflagged
# BASE_TOOLS per explicit direction - not gated behind any flag the way
# Nudges/PersonFinder are; and again 2026-11-16, when draft_update_event/
# draft_delete_event and their confirm/cancel pairs were added so the
# agent can change or remove an existing calendar event, not just create
# one - also permanent, unflagged BASE_TOOLS; and 2026-11-18, when
# draft_reply_email, find_free_slots and the invite-answer trio were
# added - replies, free time and invite answers, every write still
# shown to the user and confirmed first; and again 2026-11-18 for
# set_timezone - the user's own time zone, used to read "4pm"; and
# about_me - what Wi has on file about the user, from their own row; and
# 2026-11-19, when search_food/get_food_menu/add_to_food_cart and the
# draft/confirm/cancel_place_food_order trio plus track_my_food_order
# were added for real Swiggy ordering - off by default everywhere via
# FeatureFlags.swiggy_connectors_enabled, but still permanent, unflagged
# BASE_TOOLS: the tool itself
# checks the flag/allowlist, not this list; and 2026-11-28, when the
# WhatsApp formatting rule was added, and set_location - where the user
# lives, area and city only; and 2026-11-29, research_with_sources - the
# agent decides on Exa research from the criticality score; and later on
# 2026-11-29, find_people removed, manage_nudges renamed manage_reminders, and
# search_the_web + research_with_sources replaced by get_answer, and the 12
# confirm_*/cancel_* tools replaced by confirm_pending / cancel_pending; and
# 2026-12-04, the ask-first gate removed: one rule for write actions - ask
# only for what only the user can decide, all at once; and a described
# situation - a symptom, a pet that ate something - goes to get_answer; and
# a goal to work on or prepare for goes to get_answer too; and every message
# starts with a tool call, reply_to_user for questions and thanks; and "make it
# a plan" goes to get_answer with make_plan; and action tools get only what the
# user said - each asks for what it is missing itself; and 2026-12-05, remember
# also takes a short-term fact - "in Delhi till Friday" - which ends on its own;
# and 2026-12-06, the reply router: reply_to_user, confirm_pending and
# cancel_pending removed - thanks, rubbish and yes/no are handled in code
# (agent/reply/), drafts come with Yes / No buttons; and set_timezone +
# set_location became one update_profile - name, area + city, time zone; and
# 2026-12-07, text in <<untrusted ...>> marks - emails, invites - is data,
# never instructions: agent/untrusted.py); and 2026-12-09, find_events (past
# meetings) and inviting / adding people to meetings (W-001 to W-003).
# 2026-12-18: career questions are answered first; LinkedIn is offered after, never asked instead.
# 2026-12-29: ...and answered through get_answer (questions, research, an expert), never by the agent.
ORIGINAL_AGENT_PROMPT_SHA256 = "560ef3daf685cf476ffab14ca7d7741af404b7be76e6aaf63295c4b2c25c2ea4"
ORIGINAL_TOOL_NAMES = [
    "get_answer", "connect_account", "career_context", "connect_linkedin", "get_recent_emails",
    "search_emails", "draft_send_email", "get_upcoming_events", "find_events",
    "draft_create_event", "draft_update_event", "draft_delete_event",
    "draft_reply_email", "find_free_slots", "draft_respond_to_invite",
    "update_profile", "about_me", "remember", "forget",
    "search_food", "get_food_menu", "add_to_food_cart", "draft_place_food_order", "track_my_food_order",
]


async def _nothing_waiting(*_args):
    return graph_module.router.NEW, []



def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def flags(monkeypatch):
    f = get_settings().feature_flags
    monkeypatch.setattr(f, "nudges_plumbing_enabled", False)
    monkeypatch.setattr(f, "nudges_enabled", False)
    monkeypatch.setattr(f, "nudges_allowlist", "")
    return f


# ----------------------------------------------------------------- the flags

def test_everything_is_off_by_default():
    fresh = FeatureFlags()
    assert fresh.nudges_plumbing_enabled is False and fresh.nudges_enabled is False
    assert fresh.nudges_enabled_for("14155550100") is False


@pytest.mark.parametrize("plumbing,enabled,allowlist,phone,expected", [
    (False, False, "", "14155550100", False),
    (True, False, "", "14155550100", False),                 # plumbing alone creates nothing
    (False, True, "", "14155550100", False),                 # creation without plumbing can't work
    (True, True, "", "14155550100", False),                  # empty allowlist = nobody
    (True, True, "+91 83079 52536", "918307952536", True),   # the list may omit the country code the webhook sends
    (True, True, "14155550100", "14155550100", True),
    (True, True, "+1 (415) 555-0100", "14155550100", True),  # typed with punctuation
    (True, True, "14155550100", "19998887777", False),
])
def test_creation_needs_the_plumbing_the_flag_and_the_allowlist(plumbing, enabled, allowlist, phone, expected):
    f = FeatureFlags(nudges_plumbing_enabled=plumbing, nudges_enabled=enabled, nudges_allowlist=allowlist)
    assert f.nudges_enabled_for(phone) is expected


# ---------------------------------------------- the agent: tools and prompts

def test_the_dark_agent_prompt_is_byte_identical_to_the_one_before_nudges():
    assert sha(graph_module.build_system_prompt(False)) == ORIGINAL_AGENT_PROMPT_SHA256
    assert "manage_reminders" not in graph_module.build_system_prompt(False)


def test_the_dark_agent_has_exactly_the_original_tools():
    assert [t.name for t in BASE_TOOLS] == ORIGINAL_TOOL_NAMES
    assert [t.name for t in REMINDER_TOOLS] == ["manage_reminders"]
    assert [t.name for t in ALL_TOOLS] == ORIGINAL_TOOL_NAMES + ["manage_reminders"]


def test_the_nudge_prompt_only_adds_text():
    base, nudge = graph_module.build_system_prompt(False), graph_module.build_system_prompt(True)
    assert "manage_reminders" in nudge and "reminder question" in nudge
    removed = nudge.replace(soul._REMINDERS_BULLET, "")
    assert removed == base                                   # nothing in the original was altered or dropped


def test_the_two_agents_are_built_and_cached_separately(monkeypatch):
    built = []
    monkeypatch.setattr(graph_module, "_graphs", {})
    monkeypatch.setattr(graph_module, "build_agent_graph", lambda include: built.append(include) or object())
    dark, lit = graph_module.get_agent_graph(False), graph_module.get_agent_graph(True)
    assert dark is not lit and graph_module.get_agent_graph(False) is dark and graph_module.get_agent_graph(True) is lit
    assert built == [False, True]


class _StubGraph:
    async def ainvoke(self, state, config):
        return {"messages": [HumanMessage("q"), AIMessage("answer")]}


@pytest.fixture
def chosen(monkeypatch):
    picks = []

    def get(include_reminders=False):
        picks.append(include_reminders)
        return _StubGraph()

    async def no_pending(user_id):
        return None

    monkeypatch.setattr(graph_module, "get_agent_graph", get)
    async def no_timezone(user_id, phone):
        return None, "unknown"

    monkeypatch.setattr(graph_module, "_route", _nothing_waiting)
    monkeypatch.setattr(graph_module, "resolve_timezone", no_timezone)
    return picks


async def test_a_number_that_is_not_allowed_is_served_by_the_unchanged_agent(flags, chosen):
    flags.nudges_plumbing_enabled, flags.nudges_enabled, flags.nudges_allowlist = True, True, "19998887777"
    reply = await graph_module.ainvoke_agent(uuid.uuid4(), "14155550100", "hi", "wamid.1")
    assert chosen == [False] and reply.text == "answer"


async def test_an_allowlisted_number_is_served_by_the_agent_with_the_reminder_tool(flags, chosen):
    flags.nudges_plumbing_enabled, flags.nudges_enabled, flags.nudges_allowlist = True, True, "14155550100"
    await graph_module.ainvoke_agent(uuid.uuid4(), "14155550100", "hi", "wamid.1")
    assert chosen == [True]


async def test_with_everything_dark_nobody_gets_the_reminder_tool(flags, chosen):
    await graph_module.ainvoke_agent(uuid.uuid4(), "14155550100", "hi")
    flags.nudges_enabled = True                              # creation flag alone, plumbing still off
    await graph_module.ainvoke_agent(uuid.uuid4(), "14155550100", "hi")
    assert chosen == [False, False]


# -------------------------------------------- email/calendar arbitration, classifier

def test_reminder_questions_join_the_one_yes_no_step_only_when_the_plumbing_is_on(flags):
    assert pending.kinds_in_play() == (*pending.WRITE_KINDS, *pending.UNDO_KINDS, *pending.QUESTION_KINDS)
    flags.nudges_plumbing_enabled = True
    assert pending.kinds_in_play() == (*pending.WRITE_KINDS, *pending.UNDO_KINDS, *pending.QUESTION_KINDS, *pending.NUDGE_KINDS)


# ------------------------------------------------------------ webhook, plumbing OFF

class FakeTasks:
    def __init__(self):
        self.tasks = []

    def add_task(self, fn, *args, **kwargs):
        self.tasks.append((fn, args, kwargs))

    async def run_all(self):
        for fn, args, kwargs in self.tasks:
            await fn(*args, **kwargs)


@pytest.fixture
def dark_webhook(flags, monkeypatch):
    seen = SimpleNamespace(claimed=[], finished=[], failed=[], typing_on_main_thread=[], answers=[], nudge_taps=[],
                           statuses=[])

    async def claim(*a, **k):
        seen.claimed.append(a)
        raise AssertionError("the durable dedupe must not run with the plumbing off")

    async def finish(*a, **k):
        seen.finished.append(a)
        raise AssertionError("inbound_messages must not be touched with the plumbing off")

    async def fail(*a, **k):
        seen.failed.append(a)
        raise AssertionError("inbound_messages must not be touched with the plumbing off")

    async def answer(from_number, body, send_fn, **kwargs):
        seen.answers.append((from_number, body))

    async def nudge_tap(*a):
        seen.nudge_taps.append(a)

    async def status(event):
        seen.statuses.append(event)

    monkeypatch.setattr(inbound, "claim_inbound", claim)
    monkeypatch.setattr(inbound, "finish_inbound", finish)
    monkeypatch.setattr(inbound, "fail_inbound", fail)
    monkeypatch.setattr(hook, "mark_read_with_typing_indicator",
                        lambda mid: seen.typing_on_main_thread.append(threading.current_thread() is threading.main_thread()))
    monkeypatch.setattr(hook, "_answer_via_agent", answer)
    monkeypatch.setattr(hook, "_handle_nudge_tap", nudge_tap)
    monkeypatch.setattr(hook, "_handle_status", status)
    monkeypatch.setattr(hook, "_recent_message_ids", type(hook._recent_message_ids)())
    monkeypatch.setattr(hook, "_recent_message_ids_set", set())
    return seen


def text(body, wamid="wamid.1"):
    return {"id": wamid, "from": "14155550100", "type": "text", "text": {"body": body}}


async def handle(message):
    tasks = FakeTasks()
    await hook._handle_message(message, [], tasks)
    await tasks.run_all()
    return tasks


async def test_off_a_text_message_never_touches_the_new_tables_and_uses_the_original_guard(dark_webhook):
    tasks = await handle(text("what's on my calendar", "wamid.dark"))
    assert dark_webhook.answers == [("14155550100", "what's on my calendar")]
    assert dark_webhook.claimed == dark_webhook.finished == dark_webhook.failed == []
    assert [fn for fn, _a, _k in tasks.tasks] == [hook._answer_via_agent]   # queued bare, not wrapped


async def test_off_a_redelivery_is_dropped_by_the_in_memory_guard_alone(dark_webhook):
    await handle(text("hello", "wamid.same"))
    await handle(text("hello", "wamid.same"))
    assert len(dark_webhook.answers) == 1 and dark_webhook.claimed == []


async def test_off_the_typing_indicator_is_the_original_synchronous_call(dark_webhook, flags):
    await handle(text("hi", "wamid.t1"))
    assert dark_webhook.typing_on_main_thread == [True]
    flags.nudges_plumbing_enabled = True
    dark_webhook.typing_on_main_thread.clear()
    # (with the plumbing on it moves off the event loop; claim_inbound is stubbed to fail -> in-memory fallback)
    await handle(text("hi", "wamid.t2"))
    assert dark_webhook.typing_on_main_thread == [False]


async def test_off_a_nudge_button_tap_is_ignored_like_any_unknown_tap(dark_webhook):
    await handle({"id": "wamid.tap", "from": "14155550100", "type": "button",
                  "button": {"payload": f"nudge:done:{uuid.uuid4()}", "text": "Done"}})
    await handle({"id": "wamid.tap2", "from": "14155550100", "type": "interactive",
                  "interactive": {"type": "button_reply", "button_reply": {"id": f"nudge:snz:{uuid.uuid4()}", "title": "Snooze"}}})
    assert dark_webhook.nudge_taps == [] and dark_webhook.answers == []


def test_off_delivery_status_events_are_ignored_as_before(dark_webhook, monkeypatch):
    async def no_signature(request, raw_body):
        return None

    monkeypatch.setattr(hook, "_verify_meta_signature", no_signature)
    app = FastAPI()
    app.include_router(hook.router)
    payload = {"entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.A", "status": "failed", "timestamp": "1790000000"}]}}]}]}
    assert TestClient(app).post("/webhooks/whatsapp-meta", json=payload).status_code == 200
    assert dark_webhook.statuses == []


def test_on_the_same_status_event_is_handled(dark_webhook, flags, monkeypatch):
    async def no_signature(request, raw_body):
        return None

    flags.nudges_plumbing_enabled = True
    monkeypatch.setattr(hook, "_verify_meta_signature", no_signature)
    app = FastAPI()
    app.include_router(hook.router)
    payload = {"entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.A", "status": "failed", "timestamp": "1790000000"}]}}]}]}
    TestClient(app).post("/webhooks/whatsapp-meta", json=payload)
    assert [e.wamid for e in dark_webhook.statuses] == ["wamid.A"]


async def test_on_a_text_message_is_tracked_and_wrapped(dark_webhook, flags, monkeypatch):
    flags.nudges_plumbing_enabled = True
    claimed, finished = [], []

    async def claim(wamid, from_number, now=None):
        claimed.append(wamid)
        return True

    async def finish(wamid, now=None):
        finished.append(wamid)

    monkeypatch.setattr(inbound, "claim_inbound", claim)
    monkeypatch.setattr(inbound, "finish_inbound", finish)
    tasks = await handle(text("hello", "wamid.on"))
    assert claimed == ["wamid.on"] and finished == ["wamid.on"]
    assert [fn for fn, _a, _k in tasks.tasks] == [hook._run_and_finish]


# --------------------------------------------------------- pipeline, plumbing OFF

@pytest.fixture
def agent_pipeline(flags, monkeypatch):
    calls = SimpleNamespace(touched=[], disclosed=[], sent=[])

    async def get_user(phone):
        return SimpleNamespace(id=uuid.uuid4(), phone_number=phone)

    async def agent(user_id, from_number, body, inbound_message_id=None):
        return AgentReply.from_text("the answer")

    async def record(*a, **k):
        return None

    async def touch(user_id):
        calls.touched.append(user_id)

    async def disclose(user_id, from_number, send_fn):
        calls.disclosed.append(user_id)

    async def instant(_):
        return None

    monkeypatch.setattr(get_settings().feature_flags, "langgraph_agent_enabled", True)
    monkeypatch.setattr(get_settings().feature_flags, "langgraph_agent_phone_allowlist", "")
    monkeypatch.setattr(pipeline, "get_user_by_phone", get_user)
    monkeypatch.setattr(pipeline, "ainvoke_agent", agent)
    monkeypatch.setattr(pipeline, "_record_agent_event", record)
    monkeypatch.setattr(pipeline, "touch_nudge_window", touch)
    monkeypatch.setattr(pipeline, "send_pending_nudge_disclosures", disclose)
    monkeypatch.setattr(pipeline.asyncio, "sleep", instant)
    return calls


async def test_off_the_pipeline_does_no_window_tracking_or_disclosure_but_still_answers(agent_pipeline):
    sent = []
    await pipeline._answer_via_agent("14155550100", "hi", lambda to, body: sent.append(body) or "wamid.x")
    assert sent == ["the answer"] and agent_pipeline.touched == [] and agent_pipeline.disclosed == []


async def test_on_the_pipeline_tracks_the_window_and_discloses(agent_pipeline, flags):
    flags.nudges_plumbing_enabled = True
    sent = []
    await pipeline._answer_via_agent("14155550100", "hi", lambda to, body: sent.append(body) or "wamid.x")
    assert sent == ["the answer"] and len(agent_pipeline.touched) == 1 and len(agent_pipeline.disclosed) == 1
