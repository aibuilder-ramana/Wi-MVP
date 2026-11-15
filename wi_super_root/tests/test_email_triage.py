"""Email triage: the prompt's answer parsing, which emails get a model call,
and what is stored. The database and the model are faked."""
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from llm_gateway.budget import LLMBudgetExceeded
from wi_common.db.models import TriageDecision
from wi_super_root.agent.triage import classify, consumer, store
from wi_super_root.agent.vendor.executive_ai_assistant.triage import system_prompt

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=timezone.utc)


def _ms(dt: datetime) -> str:
    return str(int(dt.timestamp() * 1000))


# --- parsing -------------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ('{"decision": "respond", "urgent": true}', ("respond", True)),
    ('{"decision": "IGNORE", "urgent": false}', ("ignore", False)),
    ('{"decision": "notify", "urgent": "yes"}', ("notify", False)),   # only a real true counts
    ('{"decision": "question"}', ("notify", False)),                   # unknown -> notify
    ("not json", ("notify", False)),
    ("[]", ("notify", False)),
])
def test_unusable_answers_become_notify(raw, expected):
    result = classify.parse(raw)
    assert (result.decision, result.urgent) == expected


def test_the_prompt_names_the_user_and_asks_for_json_only():
    prompt = system_prompt("Asha")
    assert "Asha's executive assistant" in prompt and '"decision"' in prompt
    assert "{name}" not in prompt
    assert "the user's executive assistant" in system_prompt("")


# --- consumer ------------------------------------------------------------------------

@pytest.fixture
def db(monkeypatch):
    state = SimpleNamespace(saved=[], triaged=set(), own={"me@x.com"}, name="Asha", calls=[])

    async def already_triaged(session, user_id, source_id):
        return source_id in state.triaged

    async def own_addresses(session, user_id):
        return state.own

    async def first_name(session, user_id):
        return state.name

    async def save(session, **kwargs):
        state.saved.append(kwargs)

    monkeypatch.setattr(store, "already_triaged", already_triaged)
    monkeypatch.setattr(store, "own_addresses", own_addresses)
    monkeypatch.setattr(store, "first_name", first_name)
    monkeypatch.setattr(store, "save", save)
    monkeypatch.setattr(classify, "model_name", lambda: "gpt-test")

    @asynccontextmanager
    async def session_factory():
        yield object()

    async def llm(system, user):
        state.calls.append((system, user))
        return '{"decision": "respond", "urgent": true}'

    state.handler = consumer.build_handler(llm=llm, session_factory=session_factory, clock=lambda: NOW)
    return state


def _event(**meta):
    base = {"labels": ["INBOX"], "message_id": "m1", "thread_id": "t1", "sender": "Bo <bo@y.com>",
            "internal_date": _ms(NOW - timedelta(hours=1))}
    base.update(meta)
    return SimpleNamespace(id=1, user_id=uuid.uuid4(), source_id=uuid.uuid4(), metadata=base)


async def test_a_received_email_is_classified_and_only_ids_and_the_decision_are_stored(db):
    event = _event()
    assert await db.handler(event, "Subject: Contract\n\nCan you sign by Friday?") == "respond"
    [(system, user)] = db.calls
    assert "Asha" in system and "Can you sign by Friday?" in user
    [saved] = db.saved
    assert saved["message_id"] == "m1" and saved["thread_id"] == "t1"
    assert saved["decision"] == TriageDecision.RESPOND and saved["urgent"] is True
    assert saved["received_at"] == NOW - timedelta(hours=1)
    assert saved["model"] == "gpt-test" and saved["prompt_version"] == classify.PROMPT_VERSION
    assert not any("Contract" in str(v) or "sign" in str(v) for v in saved.values())


@pytest.mark.parametrize("meta,outcome", [
    ({"labels": ["SENT"]}, "from_self"),
    ({"labels": [], "sender": "Me <ME@x.com>"}, "from_self"),
    ({"internal_date": _ms(NOW - timedelta(days=4))}, "too_old"),
    ({"message_id": None}, "no_message_id"),
])
async def test_emails_that_need_no_call_are_skipped(db, meta, outcome):
    assert await db.handler(_event(**meta), "text") == outcome
    assert db.calls == [] and db.saved == []


async def test_a_repeated_event_makes_no_second_call(db):
    event = _event()
    db.triaged.add(event.source_id)
    assert await db.handler(event, "text") == "duplicate_event"
    assert db.calls == []


async def test_over_budget_stores_nothing(db, monkeypatch):
    async def broke(system, user):
        raise LLMBudgetExceeded("spent")

    @asynccontextmanager
    async def session_factory():
        yield object()

    handler = consumer.build_handler(llm=broke, session_factory=session_factory, clock=lambda: NOW)
    assert await handler(_event(), "text") == "over_budget"
    assert db.saved == []


async def test_a_long_email_is_cut_before_the_call(db):
    await db.handler(_event(), "x" * (classify.MAX_EMAIL_CHARS + 500))
    assert len(db.calls[0][1]) == classify.MAX_EMAIL_CHARS


async def test_the_consumer_does_nothing_while_the_flag_is_off(monkeypatch):
    from wi_common.config import get_settings

    monkeypatch.setattr(get_settings().feature_flags, "email_triage_consumer_enabled", False)
    started = []
    monkeypatch.setattr(consumer, "run_kafka_consumer_loop", lambda *a, **k: started.append(a))
    await consumer.run()
    assert started == []
