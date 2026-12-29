"""Shared test setup for wi_super_root."""
import pytest

from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.waiting import open_items
from wi_super_root.config import get_settings
from wi_super_root.criticality import local as criticality_local


@pytest.fixture(autouse=True)
def _no_expert_offer_calls(monkeypatch):
    """The expert after a researched WhatsApp answer asks wi-expert over the
    network (agent/answers/expert_offer.py): never from tests. A test that
    wants an offer sets `expert_offer.offer` itself."""
    from wi_super_root.agent.answers import expert_offer

    async def none(*_args, **_kwargs):
        return None

    monkeypatch.setattr(expert_offer, "offer", none)


@pytest.fixture(autouse=True)
def _no_jev_calls(monkeypatch):
    """The criticality check runs in-process once JEV_API_KEY is set; a key in
    a local .env must never send a test's words to Jev. A test that wants the
    in-process path sets `configured` itself."""
    monkeypatch.setattr(criticality_local, "configured", lambda: False)


@pytest.fixture(autouse=True)
def _no_clarification_model_calls(monkeypatch):
    """Clarification inside get_answer is on by default in production; in
    tests it is off unless a test turns it on (test_clarify_question.py
    stubs its model), so no test ever reaches a real model through it. The
    second reading on high-stakes questions is off too, unless a test turns
    it on with its model stubbed."""
    monkeypatch.setattr(get_settings().agent, "clarify_in_answer", "off")
    monkeypatch.setattr(get_settings().agent, "clarify_second_reading", False)


@pytest.fixture(autouse=True)
def _no_topic_model_call(monkeypatch):
    """Whether a web message starts a new topic (agent/reply/topic.py) is a
    model call; in tests every message stays in its chat unless a test
    (test_web_topic.py, test_web_chat.py) says otherwise."""
    from wi_super_root.agent.reply import topic  # noqa: PLC0415 - imports the model client

    async def same(_message, _title, _recent, *, user_id):
        return topic.SAME

    monkeypatch.setattr(topic, "decide", same)


@pytest.fixture(autouse=True)
def _no_second_look_model_call(monkeypatch):
    """The second look at free-text answers (agent/reply/second_look.py) is
    a model call; in tests the router's reading stands unless a test
    (test_second_look.py) says otherwise."""
    from wi_super_root.agent.reply import second_look  # noqa: PLC0415 - imports the model client

    async def content(_message, _item, *, user_id):
        return second_look.CONTENT

    monkeypatch.setattr(second_look, "verdict", content)


@pytest.fixture(autouse=True)
def _one_google_account(monkeypatch):
    """Drafts ask which Google account they're for (connections/google.py
    account_to_use, a database read); in tests the user has one account,
    so none is named, unless a test sets up several."""
    from wi_super_root.agent.tools.google import calendar_tool, email_tool  # noqa: PLC0415 - tools import the graph's deps

    async def one_account(_user_id, _wanted):
        return "", None

    monkeypatch.setattr(calendar_tool, "account_to_use", one_account)
    monkeypatch.setattr(email_tool, "account_to_use", one_account)

    async def connected(_user_id):
        return None          # Google is connected: draft (test_connect_first.py covers the other case)

    monkeypatch.setattr(calendar_tool, "connect_first", connected)
    monkeypatch.setattr(email_tool, "connect_first", connected)


@pytest.fixture(autouse=True)
def _messages_are_not_held_for_merging(monkeypatch):
    """Production waits for a short pause before answering, so messages sent
    close together are answered as one (whatsapp/inbox.py). Tests answer at
    once unless a test (test_message_merging.py) turns the wait on."""
    monkeypatch.setattr(get_settings().agent, "message_merge_seconds", 0.0)


@pytest.fixture(autouse=True)
def _no_waiting_requests_in_the_database(monkeypatch):
    """The action tools read and finish their waiting request in Postgres
    (drafts/missing_details.recall / done); in tests nothing is waiting unless a
    test says so."""
    async def recall(user_id, tool):
        return {}

    async def done(user_id, tool):
        return None

    monkeypatch.setattr(missing_details, "recall", recall)
    monkeypatch.setattr(missing_details, "done", done)


@pytest.fixture(autouse=True)
def _no_open_items_in_the_database(monkeypatch):
    """Clarifying questions, plan offers and tool questions are saved as open
    items (waiting/open_items.py); in tests they get a fixed ref and nothing
    is parked or offered again unless a test says so (test_open_items.py
    uses the real functions on a fake store)."""
    async def open_item(user_id, kind, payload):
        return "0123abcd"

    async def park_older(user_id, kind):
        return None

    async def remember_sent(buttons, wamid):
        return None

    monkeypatch.setattr(open_items, "open_item", open_item)
    monkeypatch.setattr(open_items, "park_older", park_older)
    monkeypatch.setattr(open_items, "remember_sent", remember_sent)


@pytest.fixture(autouse=True)
def _reminder_times_read_without_a_model(monkeypatch):
    """Reminder times are read by a model (wi_nudges/reading.py); the
    reminder tests here run wi_nudges for real, so a stand-in reads their
    phrases (wi_nudges/testing.py) - no test ever reaches a real model."""
    from wi_nudges import reading, testing

    monkeypatch.setattr(reading, "read", testing.read_without_a_model)
    monkeypatch.setattr(reading, "read_setting", testing.read_setting_without_a_model)


@pytest.fixture(autouse=True)
def _turns_locked_in_process_only(monkeypatch):
    """The cross-process turn lock (whatsapp/turn_lock.py) needs Postgres;
    elsewhere it is a no-op. test_exactly_once_db.py tests the real one."""
    import contextlib

    from wi_super_root.whatsapp import turn_lock

    @contextlib.asynccontextmanager
    async def no_lock(from_number, wait_seconds):
        yield True

    monkeypatch.setattr(turn_lock, "across_processes", no_lock)


@pytest.fixture(autouse=True)
def _email_sends_at_once(monkeypatch):
    """Undo for email (agent/waiting/undo_send.py) delays a confirmed send by
    AGENT_UNDO_SEND_SECONDS in production; in tests a yes sends at once
    unless a test turns the window on (test_undo_send.py)."""
    monkeypatch.setattr(get_settings().agent, "undo_send_seconds", 0)


@pytest.fixture(autouse=True)
def _calendar_events_are_drafted(monkeypatch):
    """Holds with no attendees are added at once with [Undo] in production
    (calendar_tool._add_at_once); tests draft every event unless a test turns
    that on (test_calendar_tool.py)."""
    monkeypatch.setattr(get_settings().agent, "calendar_holds_at_once", False)


@pytest.fixture(autouse=True)
def _no_live_cv_reading_for_the_expert_search(monkeypatch):
    # The expert search reads role and employer from the CV with the fast model (2026-12-18):
    # never live in tests. Tests that check it set their own.
    from wi_super_root.experts import enrich

    async def none(_text, _usage):
        return {}

    monkeypatch.setattr(enrich, "_cv_facts", none)
