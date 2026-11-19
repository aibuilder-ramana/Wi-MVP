"""wi_web_service/circle/serialize.py: the Circle Intelligence JSON, from real
expertise_* rows in a disposable Postgres (NUDGES_TEST_DATABASE_URL, the same
throwaway database CI's nudges tests use; skipped without it). The pure
helpers run everywhere."""
import os
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_web_service.circle import serialize
from wi_web_service.circle.serialize import ask_rows, relative_time, tie_label

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")


def _ago(days: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


# --- pure helpers -------------------------------------------------------------------

@pytest.mark.parametrize(("days", "label"), [
    (0, "Today"), (1, "Yesterday"), (5, "5 days ago"), (13, "13 days ago"),
    (14, "2 weeks ago"), (59, "8 weeks ago"), (60, "2 months ago"), (364, "12 months ago"), (365, "Over a year ago"),
])
def test_relative_time(days, label):
    assert relative_time(_ago(days)) == label


@pytest.mark.parametrize("value", [None, "", "not a date"])
def test_relative_time_unknown(value):
    assert relative_time(value) == "Unknown"


def test_relative_time_accepts_a_z_suffix():
    assert relative_time(datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")) == "Today"


@pytest.mark.parametrize(("strength", "label"), [(0.95, "Very close"), (0.8, "Very close"), (0.6, "Close"), (0.4, "Regular"), (0.1, "Occasional")])
def test_tie_label(strength, label):
    assert tie_label(strength) == label


def test_ask_rows_ranks_and_explains_each_match():
    person = SimpleNamespace(id="p1", name="  maya rao", relationship={"type": "colleague", "relationship_strength": 0.7}, circle_override=None)
    score = SimpleNamespace(topic_id="t1", expertise_kind="durable", expertise_score=0.876)
    rows = ask_rows([{"person": person, "best_score": score}] * 10, {"t1": "Kubernetes"}, limit=3)

    assert [r["rank"] for r in rows] == [1, 2, 3]
    assert rows[0] == {
        "rank": 1, "id": "p1", "name": "  maya rao", "initial": "M", "circle": "work", "circle_label": "Work",
        "topic": "Kubernetes", "line": "Professional in Kubernetes · 0.88 · close relationship",
    }


def test_ask_rows_falls_back_to_the_topic_id_and_a_raw_kind():
    person = SimpleNamespace(id="p", name="", relationship=None, circle_override="family")
    score = SimpleNamespace(topic_id="t9", expertise_kind="new_kind", expertise_score=0.5)
    row = ask_rows([{"person": person, "best_score": score}], {})[0]
    assert (row["initial"], row["circle"], row["topic"]) == ("?", "family", "t9")
    assert row["line"].startswith("new_kind in t9")


# --- against Postgres ---------------------------------------------------------------

requires_db = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest_asyncio.fixture
async def db():
    from wi_common.db.models import (
        Base,
        ExpertiseClaim,
        ExpertiseClaimEvidence,
        ExpertisePerson,
        ExpertisePersonTopicScore,
        ExpertiseSourceObject,
        ExpertiseTopic,
        User,
    )
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # these tests TRUNCATE - never a real database
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    tables = [User, ExpertiseTopic, ExpertisePerson, ExpertiseSourceObject, ExpertiseClaim, ExpertiseClaimEvidence, ExpertisePersonTopicScore]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        await conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _world(session):
    """One owner with five contacts across circles, two topics, claims (one
    disputed), evidence, and one contact who is also a real Wi user."""
    from wi_common.db.models import (
        ExpertiseClaim,
        ExpertiseClaimEvidence,
        ExpertisePerson,
        ExpertisePersonTopicScore,
        ExpertiseSourceObject,
        ExpertiseTopic,
        User,
    )

    owner = User(id=uuid.uuid4(), email="owner@example.test", invite_code="OWNER001")
    other = User(id=uuid.uuid4(), email="maya@example.test", invite_code="MAYA0001")   # Maya is on Wi
    session.add_all([owner, other])
    await session.flush()
    uid = owner.id

    def person(pid, name, rel_type, strength, days, **extra):
        return ExpertisePerson(
            id=pid, user_id=uid, name=name,
            relationship={"type": rel_type, "relationship_strength": strength,
                          "last_interaction_at": _ago(days), "channels_used": ["email", "whatsapp"]},
            **extra,
        )

    session.add_all([
        ExpertiseTopic(id="t-k8s", user_id=uid, label="Kubernetes"),
        ExpertiseTopic(id="t-ivf", user_id=uid, label="IVF"),
        person("p-maya", "Maya Rao", "colleague", 0.9, 3, email="maya@example.test", known_person_ids=["p-ravi", "p-elsewhere"]),
        person("p-ravi", "Ravi Iyer", "colleague", 0.5, 200),
        person("p-anu", "Anu Rao", "family", 0.7, 20),
        person("p-dev", "Dev Shah", "friend", 0.3, 400, circle_override="family"),   # user moved him
        person("p-ghost", "Ghost", "stranger", 0.2, 10),                              # unknown type -> unsorted
        ExpertiseSourceObject(id="s1", user_id=uid, source_type="gmail", object_type="email", content="x",
                              occurred_at=datetime(2026, 3, 4, tzinfo=UTC)),
        ExpertiseSourceObject(id="s2", user_id=uid, source_type="calendar", object_type="event", content="y",
                              occurred_at=datetime(2026, 5, 6, tzinfo=UTC)),
    ])
    await session.flush()

    def claim(cid, subject, topic, predicate, weight, status="active"):
        return ExpertiseClaim(id=cid, user_id=uid, subject_type="person", subject_id=subject, predicate=predicate,
                              object_type="topic", object_id=topic, claim_role="primary", contribution_weight=weight,
                              confidence=0.8, status=status, observed_at=datetime(2026, 4, 1, tzinfo=UTC))

    def score(sid, pid, tid, value, claims):
        return ExpertisePersonTopicScore(
            id=sid, user_id=uid, person_id=pid, topic_id=tid, expertise_kind="durable", expertise_score=value,
            confidence=0.7, direct_evidence_score=0.9, peer_evidence_score=0.1, public_evidence_score=0.0,
            source_diversity_score=0.5, recency_score=0.4, evidence_count=2, claim_ids=claims,
        )

    session.add_all([
        claim("c-maya", "p-maya", "t-k8s", "has_expertise", 0.9),
        claim("c-maya-weak", "p-maya", "t-k8s", "has_experience", 0.2),
        claim("c-ravi", "p-ravi", "t-k8s", "has_experience", 0.5, status="disputed"),
        claim("c-anu", "p-anu", "t-ivf", "recently_experienced", 0.8),
    ])
    await session.flush()
    session.add_all([
        ExpertiseClaimEvidence(id="e1", user_id=uid, claim_id="c-maya", source_object_id="s1", evidence_type="direct_statement",
                               evidence_strength=0.9, evidence_strength_label="strong", evidence_span={"text": "I run our k8s clusters"}),
        ExpertiseClaimEvidence(id="e2", user_id=uid, claim_id="c-maya-weak", source_object_id="s1", evidence_type="mention",
                               evidence_strength=0.3),   # same source as e1: shown once
        ExpertiseClaimEvidence(id="e3", user_id=uid, claim_id="c-maya", source_object_id="s2", evidence_type="calendar_event",
                               evidence_strength=0.5),
        score("sc-maya", "p-maya", "t-k8s", 0.91, ["c-maya", "c-maya-weak"]),
        score("sc-ravi", "p-ravi", "t-k8s", 0.75, ["c-ravi"]),          # every claim disputed
        score("sc-anu", "p-anu", "t-ivf", 0.65, ["c-anu"]),
        score("sc-maya-ivf", "p-maya", "t-ivf", 0.3, []),               # below the overview's 0.6 bar
    ])
    await session.flush()
    return uid


@requires_db
async def test_overview_groups_people_into_circles(db):
    uid = await _world(db)
    overview = await serialize.build_overview(db, uid)

    assert overview["total_people"] == 5 and overview["on_wi_count"] == 1
    circles = {c["key"]: c for c in overview["circles"]}
    assert list(circles) == ["family", "friends", "work", "hood", "community", "unsorted"]
    assert (circles["work"]["count"], circles["family"]["count"], circles["friends"]["count"], circles["unsorted"]["count"]) == (2, 2, 0, 1)
    assert circles["work"]["avg_tie"] == 0.7
    # Ravi's only Kubernetes claim is disputed, Maya's IVF score is under 0.6
    assert circles["work"]["top_topics"] == ["Kubernetes"]
    assert circles["family"]["top_topics"] == ["IVF"]
    # A dormant member (Dev, 400 days) always gets a face, marked dormant
    assert {"initial": "D", "dormant": True} in circles["family"]["sample_people"]


@requires_db
async def test_list_people_filters_and_pages(db):
    uid = await _world(db)

    everyone = await serialize.list_people(db, uid)
    assert everyone["total"] == 5
    assert [p["name"] for p in everyone["people"]][:2] == ["Maya Rao", "Anu Rao"]   # by tie strength

    maya = everyone["people"][0]
    assert maya["on_wi"] is True and maya["role"] == "Colleague" and maya["tie_label"] == "Very close"
    assert maya["channels"] == "Email, Whatsapp" and maya["last_contact"] == "3 days ago"
    assert [t["label"] for t in maya["top_topics"]] == ["Kubernetes", "IVF"]

    async def names(**kwargs):
        return [p["name"] for p in (await serialize.list_people(db, uid, **kwargs))["people"]]

    assert await names(circle="work") == ["Maya Rao", "Ravi Iyer"]
    assert await names(circle="family") == ["Anu Rao", "Dev Shah"]
    assert await names(topic_id="t-k8s") == ["Maya Rao"]             # Ravi's match is disputed
    assert await names(filter_key="dormant") == ["Ravi Iyer", "Dev Shah"]
    assert await names(filter_key="active") == ["Maya Rao", "Anu Rao", "Ghost"]
    assert await names(filter_key="onwi") == ["Maya Rao"]
    assert await names(query="rao") == ["Maya Rao", "Anu Rao"]
    assert await names(query="colleague") == ["Maya Rao", "Ravi Iyer"]
    assert await names(sort="expertise") == ["Maya Rao", "Anu Rao", "Ravi Iyer", "Dev Shah", "Ghost"]
    page = await serialize.list_people(db, uid, limit=2, offset=2)
    assert page["total"] == 5 and len(page["people"]) == 2


@requires_db
async def test_sorting_by_recent_puts_the_most_recent_contact_first(db):
    uid = await _world(db)
    people = (await serialize.list_people(db, uid, sort="recent"))["people"]
    assert [p["name"] for p in people] == ["Maya Rao", "Ghost", "Anu Rao", "Ravi Iyer", "Dev Shah"]


@requires_db
async def test_person_detail_explains_each_topic_with_evidence(db):
    uid = await _world(db)
    detail = await serialize.person_detail(db, uid, "p-maya")

    assert detail["circle"] == "work" and detail["circle_source"] == "Detected by Wi from your conversations"
    assert detail["on_wi"] is True and detail["dormant"] is False
    k8s = detail["topics"][0]
    assert (k8s["topic"], k8s["score"], k8s["disputed"]) == ("Kubernetes", 0.91, False)
    assert k8s["claim"] == "Maya has expertise in Kubernetes (around Apr 2026)."   # the heaviest claim
    assert k8s["confidence"] == 0.8
    assert [s["label"] for s in k8s["signals"]] == ["Direct evidence", "Peer evidence", "Public evidence", "Source diversity", "Recency"]
    assert k8s["evidence"] == [   # strongest first, one row per source
        {"source_type": "gmail", "occurred_at": "Mar 2026", "evidence_type": "direct statement", "strength": "strong", "text": "I run our k8s clusters"},
        {"source_type": "calendar", "occurred_at": "May 2026", "evidence_type": "calendar event", "strength": "", "text": ""},
    ]
    assert detail["topics"][1]["claim"] == "" and detail["topics"][1]["evidence"] == []   # no claims
    # Only people in this user's own graph, never a dangling id
    assert detail["knows"] == [{"id": "p-ravi", "name": "Ravi Iyer", "initial": "R", "circle": "work"}]


@requires_db
async def test_a_disputed_topic_shows_no_score_or_claim(db):
    uid = await _world(db)
    topic = (await serialize.person_detail(db, uid, "p-ravi"))["topics"][0]
    assert topic["disputed"] is True and topic["score"] is None and topic["claim"] == ""


@requires_db
async def test_a_user_set_circle_is_labelled_as_such(db):
    uid = await _world(db)
    detail = await serialize.person_detail(db, uid, "p-dev")
    assert detail["circle"] == "family" and detail["circle_source"] == "Set by you" and detail["dormant"] is True


@requires_db
async def test_someone_elses_or_a_missing_person_is_none(db):
    uid = await _world(db)
    assert await serialize.person_detail(db, uuid.uuid4(), "p-maya") is None
    assert await serialize.person_detail(db, uid, "p-nobody") is None
