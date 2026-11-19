import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from wi_personfinder import signals
from wi_personfinder.signals import (
    CandidateSignals,
    EvidenceSignal,
    calculate_signal_score,
    frequency_label,
    request_keywords,
    text_matches_keywords,
)


def test_request_keywords_uses_context_but_drops_routing_filler():
    keywords = request_keywords(
        "Who can help me?",
        {"goal": "Raise seed funding", "constraints": ["fintech"]},
    )
    assert keywords == {"raise", "seed", "funding", "fintech"}


def test_keyword_matching_handles_simple_plural_variants():
    assert text_matches_keywords(
        "Introductions to several seed investors", {"investor"}
    )
    assert text_matches_keywords("Fundraising planning", {"fundraise"})


def test_frequency_labels_are_stable():
    assert frequency_label(1) == "low"
    assert frequency_label(3) == "medium"
    assert frequency_label(8) == "high"


def test_signal_score_rewards_topical_and_recent_interactions():
    now = datetime(2026, 10, 26, tzinfo=UTC)
    topical = CandidateSignals(
        candidate_id="a@example.com",
        display_name="A",
        email="a@example.com",
        interaction_count=5,
        topical_hit_count=2,
        last_interaction=now - timedelta(days=5),
    )
    unrelated = CandidateSignals(
        candidate_id="b@example.com",
        display_name="B",
        email="b@example.com",
        interaction_count=5,
        topical_hit_count=0,
        last_interaction=now - timedelta(days=5),
    )
    assert calculate_signal_score(topical, True, now) > calculate_signal_score(
        unrelated, True, now
    )


# --- more pure helpers --------------------------------------------------------------



def test_context_is_flattened_from_nested_values_ignoring_none_and_objects():
    flattened = list(signals._flatten_context({"a": ["x", ("y", {"z"})], "b": None, "c": 3, "d": object(), "e": True}))
    assert flattened == ["x", "y", "z", "3", "True"]


def test_short_and_numeric_tokens_are_not_keywords():
    assert request_keywords("AI for Q3 2026 in go") == set()
    assert request_keywords("hiring", None) == {"hiring"}


def test_no_keywords_never_match():
    assert text_matches_keywords("anything", set()) is False
    assert text_matches_keywords("A quarterly review", {"budget"}) is False


@pytest.mark.parametrize(("token", "stem"), [
    ("investing", "invest"), ("founders", "found"), ("companies", "compan"), ("boxes", "box"),
    ("hires", "hir"), ("cats", "cats"), ("plane", "plan"), ("go", "go"),
])
def test_stemming(token, stem):
    assert signals._stem(token) == stem


@pytest.mark.parametrize(("days", "score"), [(None, 0.0), (0, 1.0), (30, 1.0), (60, 0.75), (120, 0.5), (300, 0.25), (500, 0.1), (-3, 1.0)])
def test_recency_score_bands(days, score):
    now = datetime(2026, 10, 26, tzinfo=UTC)
    when = None if days is None else (now - timedelta(days=days)).replace(tzinfo=None)   # naive is read as UTC
    assert signals._recency_score(when, now) == score


def test_signal_score_without_keywords_gives_neutral_topic_credit():
    now = datetime(2026, 10, 26, tzinfo=UTC)
    candidate = CandidateSignals(candidate_id="a", display_name="A", email="a", interaction_count=20, last_interaction=now)
    assert calculate_signal_score(candidate, False, now) == round(0.55 * 0.5 + 0.25 + 0.20, 4)
    assert candidate.frequency == "high"


@pytest.mark.parametrize(("email", "person"), [
    ("jane@x.test", True), ("no-reply@x.test", False), ("do_not_reply@x.test", False),
    ("mailer-daemon@x.test", False), ("noreply.team@x.test", False),
])
def test_automated_senders_are_not_people(email, person):
    assert signals._looks_like_person_email(email) is person


def test_display_name_falls_back_to_the_email():
    assert signals._display_name(' "Jane Smith" ', "jane@x.test") == "Jane Smith"
    assert signals._display_name(None, "jane@x.test") == "jane@x.test"
    assert signals._normalise_email("  Jane@X.test ") == "jane@x.test"
    assert signals._normalise_email(None) == ""


def _evidence(ref, when=None, text="Quarterly sync"):
    return EvidenceSignal(source_type="gmail", reference_id=ref, observed_at=when, summary=f"Email subject: {text}",
                          searchable_text=text)


def test_evidence_sorts_topical_first_then_newest():
    keywords = {"fundraising"}
    old_topical = _evidence("a", datetime(2025, 1, 1), "Seed fundraising")       # naive -> UTC
    new_plain = _evidence("b", datetime(2026, 1, 1, tzinfo=UTC))
    undated = _evidence("c")
    ordered = sorted([undated, new_plain, old_topical], key=lambda e: signals._evidence_sort_key(e, keywords), reverse=True)
    assert [e.reference_id for e in ordered] == ["a", "b", "c"]
    assert signals._evidence_sort_key(old_topical, keywords) == (1, datetime(2025, 1, 1, tzinfo=UTC).timestamp())


def test_interactions_accumulate_per_person_and_skip_self_and_robots():
    candidates: dict = {}
    own = {"me@x.test"}

    def add(email, name, evidence, keywords=frozenset({"fundraising"})):
        signals._add_interaction(candidates, email=email, name=name, evidence=evidence, keywords=set(keywords), own_emails=own)

    add(" Jane@X.test ", None, _evidence("t1", datetime(2026, 9, 1)))
    add("jane@x.test", "Jane Smith", _evidence("t2", datetime(2026, 10, 1, tzinfo=UTC), "Seed fundraising"))
    add("jane@x.test", "Someone Else", _evidence("t2", datetime(2026, 8, 1, tzinfo=UTC)))   # same thread, older
    add("jane@x.test", None, _evidence("t3"))
    add("me@x.test", "Me", _evidence("t4"))
    add("noreply@x.test", "Bot", _evidence("t5"))
    add("", "Nobody", _evidence("t6"))

    assert list(candidates) == ["jane@x.test"]
    jane = candidates["jane@x.test"]
    assert jane.display_name == "Jane Smith"   # the first real name seen replaces the bare email, then sticks
    assert jane.interaction_count == 4
    assert jane.topical_hit_count == 1
    assert jane.last_interaction == datetime(2026, 10, 1, tzinfo=UTC)
    assert [e.reference_id for e in jane.evidence] == ["t1", "t2", "t3"]


# --- retrieve_candidate_signals (Postgres) ------------------------------------------

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")


@pytest.mark.asyncio
@pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")
async def test_retrieval_is_tenant_scoped_and_returns_nothing_until_rebuilt(monkeypatch):
    """The interaction tables were dropped (see the module docstring), so
    retrieval reads only the user's own connections and finds no one."""
    from contextlib import asynccontextmanager

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from wi_common.db.models import Base, GoogleConnection, User
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # TRUNCATEs - never a real database
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[User.__table__, GoogleConnection.__table__]))
        await conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    statements = []

    class _DB:
        @asynccontextmanager
        async def session(self):
            async with factory() as session:
                original = session.execute

                async def execute(statement, *args, **kwargs):
                    statements.append(str(statement))
                    return await original(statement, *args, **kwargs)

                session.execute = execute
                yield session
                await session.commit()

    user_id = uuid.uuid4()
    async with factory() as session:
        session.add(User(id=user_id, email="me@x.test", invite_code="PF000001"))
        await session.flush()
        session.add(GoogleConnection(user_id=user_id, google_subject_id="s", google_email="Me@X.test",
                                     encrypted_refresh_token="x"))
        await session.commit()
    monkeypatch.setattr(signals, "db_manager", _DB())
    try:
        assert await signals.retrieve_candidate_signals(user_id, "Who knows about fundraising?", {"goal": "seed"}) == []
        assert len(statements) == 1 and "google_connections.user_id" in statements[0]
    finally:
        await engine.dispose()
