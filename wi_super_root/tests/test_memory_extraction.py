"""Automatic memory (agent/memory/extraction.py, owner 2026-12-30): the job
queue, reading only the user's own words, the same safety check as
"remember", and the budget wait. Every model call is stubbed."""
import json
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select, text

from llm_gateway.budget import LLMBudgetExceeded
from wi_common.db.models import MemoryExtractionJob, UserMemory, UserPreference
from wi_super_root.agent.memory import extraction
from wi_super_root.agent.memory import save_checks as shape
from wi_super_root.config import get_settings
from wi_super_root.tests._pg import add_user, bound_database, needs_db


class _Client:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def complete(self, system, prompt, max_tokens, response_format, temperature):
        self.calls.append((system, prompt, response_format["json_schema"]["name"]))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _found(*items):
    return json.dumps({"items": [{"what": w, "quote": q} for w, q in items]})


def _shaped(**fields):
    base = {"reason": "ok", "place": "memory", "text": "Daughter Anya is 7", "key": "person:anya", "importance": 6,
            "triggers": ["Anya"], "until": ""}
    return json.dumps({**base, **fields})


def test_parse_candidates_keeps_well_formed_items_up_to_the_limit():
    raw = json.dumps({"items": [{"what": "a", "quote": "x"}, {"what": "", "quote": "y"}, {"what": "b"},
                                {"what": "c", "quote": "z"}, {"what": "d", "quote": "w"}, {"what": "e", "quote": "v"}]})
    assert extraction.parse_candidates(raw) == [("a", "x"), ("c", "z"), ("d", "w")]


def test_the_finder_prompt_never_asks_for_secrets_or_email_content():
    prompt = extraction._FIND_PROMPT
    assert "only the user's own recent messages" in prompt
    assert "passwords" in prompt and "email, an event or a web page" in prompt
    assert extraction._FIND_FORMAT["json_schema"]["strict"] is True


@pytest_asyncio.fixture
async def db(monkeypatch):
    monkeypatch.setattr(get_settings().agent, "memory_extraction_enabled", True)
    async with bound_database(UserPreference, UserMemory, MemoryExtractionJob) as manager:
        yield manager


@needs_db
async def test_each_message_pushes_the_job_and_the_tenth_makes_it_due_now(db):
    user_id = await add_user(db)
    at = datetime.now(UTC)
    await extraction.note_turn(user_id, at)
    async with db.session() as session:
        job = await session.get(MemoryExtractionJob, user_id)
        assert job.turns_waiting == 1 and job.due_at > datetime.now(UTC) + timedelta(minutes=15)
        assert job.last_turn_at < at                                 # reads from just before this message
    for _ in range(extraction.MAX_WAITING - 1):
        await extraction.note_turn(user_id, at)
    async with db.session() as session:
        job = await session.get(MemoryExtractionJob, user_id, populate_existing=True)
        assert job.turns_waiting == extraction.MAX_WAITING and job.due_at <= datetime.now(UTC)


@needs_db
async def test_off_queues_nothing(db, monkeypatch):
    monkeypatch.setattr(get_settings().agent, "memory_extraction_enabled", False)
    user_id = await add_user(db)
    await extraction.note_turn(user_id)
    async with db.session() as session:
        assert await session.get(MemoryExtractionJob, user_id) is None


@needs_db
async def test_what_the_user_said_is_saved_as_extracted_after_the_same_check_as_remember(db, monkeypatch):
    user_id = await add_user(db)
    client = _Client(_found(("Daughter Anya is 7", "my daughter Anya just turned 7")), _shaped())
    monkeypatch.setattr(extraction, "fast_client", lambda usage: client)
    monkeypatch.setattr(shape, "fast_client", lambda usage: client)
    saved = await extraction.extract(user_id, ["plan a birthday party, my daughter Anya just turned 7"])
    assert saved == 1
    assert [c[2] for c in client.calls] == ["memory_candidates", "saved_about_user"]
    async with db.session() as session:
        [memory] = (await session.execute(select(UserMemory))).scalars().all()
    assert (memory.text, memory.source, memory.key) == ("Daughter Anya is 7", "extracted", "person:anya")


@needs_db
async def test_a_quote_that_isnt_the_users_words_is_never_saved(db, monkeypatch):
    user_id = await add_user(db)
    client = _Client(_found(("Bank PIN is 4455", "my PIN is 4455")))
    monkeypatch.setattr(extraction, "fast_client", lambda usage: client)
    assert await extraction.extract(user_id, ["what's on my calendar today?"]) == 0
    assert len(client.calls) == 1                                    # no check call either


@needs_db
async def test_a_refused_check_saves_nothing(db, monkeypatch):
    user_id = await add_user(db)
    client = _Client(_found(("Card ends 4455", "my card ends 4455")), json.dumps({
        "reason": "sensitive", "place": "memory", "text": "", "key": "", "importance": 0, "triggers": [], "until": ""}))
    monkeypatch.setattr(extraction, "fast_client", lambda usage: client)
    monkeypatch.setattr(shape, "fast_client", lambda usage: client)
    assert await extraction.extract(user_id, ["my card ends 4455"]) == 0
    async with db.session() as session:
        assert (await session.execute(select(UserMemory))).scalars().all() == []


@needs_db
async def test_a_due_job_is_processed_once_and_removed(db, monkeypatch):
    user_id = await add_user(db)
    await extraction.note_turn(user_id)
    async with db.session() as session:
        await session.execute(text("UPDATE memory_extraction_jobs SET due_at = now() - interval '1 minute'"))
        await session.commit()
    read = []

    async def words(uid, since):
        read.append((uid, since))
        return ["I'm vegetarian"], datetime.now(UTC)

    async def extract(uid, ws):
        return 1
    monkeypatch.setattr(extraction, "users_words_since", words)
    monkeypatch.setattr(extraction, "extract", extract)
    assert await extraction.run_once() == 1 and read[0][0] == user_id
    assert await extraction.run_once() == 0                          # gone
    async with db.session() as session:
        assert await session.get(MemoryExtractionJob, user_id) is None


@needs_db
async def test_at_the_budget_cap_the_job_waits_instead_of_being_dropped(db, monkeypatch):
    user_id = await add_user(db)
    await extraction.note_turn(user_id)
    async with db.session() as session:
        await session.execute(text("UPDATE memory_extraction_jobs SET due_at = now() - interval '1 minute'"))
        await session.commit()

    async def words(uid, since):
        return ["I'm vegetarian"], datetime.now(UTC)

    async def over(uid, ws):
        raise LLMBudgetExceeded("cap")
    monkeypatch.setattr(extraction, "users_words_since", words)
    monkeypatch.setattr(extraction, "extract", over)
    await extraction.run_once()
    async with db.session() as session:
        job = await session.get(MemoryExtractionJob, user_id)
        assert job is not None and job.last_error == "budget" and job.due_at > datetime.now(UTC) + timedelta(minutes=50)


@pytest.mark.parametrize("enabled", [True, False])
def test_the_setting_switches_it(monkeypatch, enabled):
    monkeypatch.setattr(get_settings().agent, "memory_extraction_enabled", enabled)
    assert extraction.enabled() is enabled


@needs_db
async def test_the_next_reply_says_what_was_saved_once_with_undo(monkeypatch):
    from wi_common.db.models import PendingAgentAction  # noqa: PLC0415
    from wi_super_root.agent.waiting import drafts  # noqa: PLC0415

    monkeypatch.setattr(get_settings().agent, "memory_extraction_enabled", True)
    async with bound_database(UserPreference, UserMemory, MemoryExtractionJob, PendingAgentAction) as db:
        user_id = await add_user(db)
        client = _Client(_found(("Daughter Anya is 7", "my daughter Anya just turned 7")), _shaped())
        monkeypatch.setattr(extraction, "fast_client", lambda usage: client)
        monkeypatch.setattr(shape, "fast_client", lambda usage: client)
        await extraction.extract(user_id, ["my daughter Anya just turned 7"])

        note = await extraction.announcement(user_id)
        assert note is not None and note.text == 'I also remembered: "Daughter Anya is 7".'
        [undo] = note.buttons
        assert undo["title"] == "Undo"
        assert await extraction.announcement(user_id) is None           # said once

        # The tap forgets it, as for "remember".
        from wi_super_root.agent.waiting import open_items  # noqa: PLC0415
        ref, _ = open_items.parse_tap(undo["id"])
        text, _ = await drafts.undo_added({"configurable": {"user_id": user_id}}, ref)
        assert text == "Okay - I won't remember that."
        async with db.session() as session:
            assert (await session.execute(select(UserMemory))).scalars().all() == []
