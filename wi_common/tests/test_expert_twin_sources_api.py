"""The twin source API and background processing (X07a/b). Mock model, no web."""
import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from llm_gateway.usage import Feature
from wi_common.db.models import Expert, TwinChunk, TwinLearned, TwinSource, User
from wi_common.db.session import db_manager
from wi_common.tests.test_expert_chats_open import _seed
from wi_common.tests.test_web_live_db import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_web_service.config import get_settings
from wi_web_service.expert_onboarding import resume
from wi_web_service.twin_training import budget, extract, llm, processing

pytestmark = pytest.mark.skipif(
    not __import__("os").environ.get("NUDGES_TEST_DATABASE_URL"),
    reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres",
)


@pytest.fixture
def training_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_training_enabled", True)
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")


@pytest.fixture
def sources_on(training_on, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_sources_enabled", True)


def _expert(live_db) -> Expert:
    return live_db.get(Expert, _seed(live_db))


def _sign(client, user: User):
    client.cookies.clear()
    return sign_in(client, user.id)


def test_a_long_unpunctuated_paragraph_is_sliced_for_the_chunk_column():
    # A real page can hold a long sentence or a table cell: every piece must
    # fit twin_chunks.text (1,500) and the promised 1,200.
    text = "frontotemporal " * 400
    pieces = extract.chunks(text)
    assert pieces and all(0 < len(piece) <= extract.MAX_CHUNK_CHARS for piece in pieces)
    assert "".join(pieces).replace(" ", "") == text.replace(" ", "")


@requires_db
def test_sources_are_404_while_the_sources_flag_is_off(live_db, client, training_on):
    expert = _expert(live_db)
    me = _sign(client, live_db.get(User, expert.user_id))
    response = me.post("/api/me/expert/twin/sources", json={"url": "https://example.com", "role": "own"})
    assert response.status_code == 404


@requires_db
def test_creating_a_link_returns_reading_and_spawns_processing(live_db, client, sources_on, monkeypatch):
    expert = _expert(live_db)
    spawned = []
    monkeypatch.setattr(processing, "spawn", lambda source_id, **kw: spawned.append((source_id, kw)))
    me = _sign(client, live_db.get(User, expert.user_id))
    response = me.post("/api/me/expert/twin/sources", json={"url": "https://example.com/page", "role": "reference"})
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "reading" and body["role"] == "reference" and body["kind"] == "link"
    assert spawned and str(spawned[0][0]) == body["id"]


@requires_db
def test_creating_a_file_extracts_text_and_spawns(live_db, client, sources_on, monkeypatch):
    expert = _expert(live_db)
    spawned = []
    monkeypatch.setattr(processing, "spawn", lambda source_id, **kw: spawned.append((source_id, kw)))
    monkeypatch.setattr(resume, "extract_text", lambda data: ("pdf", "A readable source. " * 20))
    me = _sign(client, live_db.get(User, expert.user_id))
    response = me.post("/api/me/expert/twin/sources/file", data={"role": "own"},
                       files={"file": ("notes.pdf", b"%PDF-fake", "application/pdf")})
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "file" and body["title"] == "notes.pdf" and body["status"] == "reading"
    assert spawned and spawned[0][1]["text"].startswith("A readable source")


@requires_db
def test_processing_saves_points_chunks_and_review_activates_the_source(live_db, client, sources_on):
    expert = _expert(live_db)
    source = live_db.add(TwinSource(expert_id=expert.id, kind="file", role="own", title="Notes", status="reading"))
    asyncio_run = __import__("asyncio").run
    asyncio_run(processing.process(source.id, text=(
        "Dogs need fresh water every day. Ear pain can be urgent. Ask about the pet's age. "
        "Keep the ear dry. See a vet for a discharge. Sudden food changes upset digestion."
    ), title="Notes"))
    source = live_db.get(TwinSource, source.id)
    assert source.status == "review" and source.error is None and source.content_hash
    points = live_db.scalars(select(TwinLearned).where(TwinLearned.source_id == source.id))
    chunks = live_db.scalars(select(TwinChunk).where(TwinChunk.source_id == source.id))
    assert len(points) >= 5 and chunks and all(len(chunk.embedding) == 1536 for chunk in chunks)

    me = _sign(client, live_db.get(User, expert.user_id))
    detail = me.get(f"/api/me/expert/twin/sources/{source.id}").json()
    kept = [points[0].id, points[1].id]
    dropped = [point.id for point in points[2:]]
    review = me.post(f"/api/me/expert/twin/sources/{source.id}/review", json={
        "kept": [str(point) for point in kept], "dropped": [str(point) for point in dropped],
    })
    assert review.status_code == 200 and review.json()["status"] == "active"
    assert [point["status"] for point in review.json()["learned"]] == ["kept", "kept"] + ["dropped"] * len(dropped)
    knowledge = me.get("/api/me/expert/twin/knowledge").json()
    assert any(item["id"] == str(source.id) and item["status"] == "active" for item in knowledge["sources"])


@requires_db
def test_retry_a_failed_link_and_delete_it(live_db, client, sources_on, monkeypatch):
    expert = _expert(live_db)
    spawned = []
    monkeypatch.setattr(processing, "spawn", lambda source_id, **kw: spawned.append(source_id))
    source = live_db.add(TwinSource(expert_id=expert.id, kind="link", role="own", url="https://example.com",
                                    status="failed", error="timeout"))
    me = _sign(client, live_db.get(User, expert.user_id))
    retried = me.post(f"/api/me/expert/twin/sources/{source.id}/retry")
    assert retried.status_code == 200 and retried.json()["status"] == "reading" and retried.json()["error"] is None
    assert spawned == [source.id]
    assert me.delete(f"/api/me/expert/twin/sources/{source.id}").status_code == 204
    assert live_db.get(TwinSource, source.id) is None


@requires_db
def test_a_stale_reading_source_becomes_failed(live_db, sources_on):
    expert = _expert(live_db)
    old = datetime(2020, 1, 1, tzinfo=UTC)
    source = live_db.add(TwinSource(expert_id=expert.id, kind="link", role="own", url="https://example.com",
                                    status="reading", updated_at=old))
    async def run():
        async with db_manager.session() as session:
            await processing.mark_stale(session, expert.id)
    __import__("asyncio").run(run())
    assert live_db.get(TwinSource, source.id).status == "failed"
    assert live_db.get(TwinSource, source.id).error == "interrupted"


# ---------------------------------------------------------------- sources budget and batching (D27)

def test_embed_many_batches_64_keeps_order_and_uses_the_sources_feature(training_on, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    calls: list[tuple[int, Feature]] = []

    async def fake_get_embeddings(texts, *, api_key=None, model="", usage):
        calls.append((len(texts), usage.feature))
        return [[float(text[1:])] + [0.0] * 1535 for text in texts], "fake"

    monkeypatch.setattr(llm, "get_embeddings", fake_get_embeddings)
    vectors = asyncio.run(llm.embed_many([f"t{i}" for i in range(130)], uuid.uuid4(),
                                         feature=Feature.EXPERT_TWIN_SOURCES))
    assert [size for size, _ in calls] == [64, 64, 2]
    assert all(feature == Feature.EXPERT_TWIN_SOURCES for _, feature in calls)
    assert len(vectors) == 130
    assert all(vector is not None and len(vector) == 1536 for vector in vectors)
    assert [vector[0] for vector in vectors] == [float(i) for i in range(130)]


def test_embed_many_a_failed_batch_only_loses_that_batch(training_on, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    calls = 0

    async def fake_get_embeddings(texts, *, api_key=None, model="", usage):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("embeddings down")
        return [[0.01] * 1536 for _ in texts], "fake"

    monkeypatch.setattr(llm, "get_embeddings", fake_get_embeddings)
    vectors = asyncio.run(llm.embed_many([f"t{i}" for i in range(130)], uuid.uuid4(),
                                         feature=Feature.EXPERT_TWIN_SOURCES))
    assert len(vectors) == 130
    assert all(vector is not None for vector in vectors[:64])
    assert all(vector is None for vector in vectors[64:128])
    assert all(vector is not None for vector in vectors[128:])


@requires_db
def test_a_source_uses_the_sources_feature_and_keeps_training_at_zero(live_db, training_on, monkeypatch):
    expert = live_db.get(Expert, _seed(live_db))
    source = live_db.add(TwinSource(expert_id=expert.id, kind="file", role="own", title="Notes", status="reading"))
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    features: list[Feature] = []

    async def fake_get_embeddings(texts, *, api_key=None, model="", usage):
        features.append(usage.feature)
        return [[0.01] * 1536 for _ in texts], "fake"

    async def fake_points(text, *, expert_user_id, live, feature=Feature.EXPERT_TWIN_TRAINING):
        features.append(feature)
        return ["A point"] * 5

    monkeypatch.setattr(llm, "get_embeddings", fake_get_embeddings)
    monkeypatch.setattr(extract, "points", fake_points)
    text = "\n\n".join("word " * 120 for _ in range(98))
    asyncio.run(processing.process(source.id, text=text, title="Notes"))
    source = live_db.get(TwinSource, source.id)
    assert source.status == "review" and source.error is None
    assert len(live_db.scalars(select(TwinChunk).where(TwinChunk.source_id == source.id))) == 98
    assert len(live_db.scalars(select(TwinLearned).where(TwinLearned.source_id == source.id))) == 5
    assert features and set(features) == {Feature.EXPERT_TWIN_SOURCES}

    async def training_used() -> int:
        async with live_db.factory() as session:
            return await budget.used_today(session, expert.user_id)

    assert asyncio.run(training_used()) == 0


@requires_db
def test_a_failed_embedding_batch_keeps_the_other_chunks_and_the_points(live_db, training_on, monkeypatch):
    expert = live_db.get(Expert, _seed(live_db))
    source = live_db.add(TwinSource(expert_id=expert.id, kind="file", role="own", title="Notes", status="reading"))
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    calls = 0

    async def fake_get_embeddings(texts, *, api_key=None, model="", usage):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("embeddings down")
        return [[0.01] * 1536 for _ in texts], "fake"

    async def fake_points(text, *, expert_user_id, live, feature=Feature.EXPERT_TWIN_TRAINING):
        return ["A point"] * 5

    monkeypatch.setattr(llm, "get_embeddings", fake_get_embeddings)
    monkeypatch.setattr(extract, "points", fake_points)
    text = "\n\n".join("word " * 120 for _ in range(70))
    asyncio.run(processing.process(source.id, text=text, title="Notes"))
    source = live_db.get(TwinSource, source.id)
    assert source.status == "review" and source.error is None
    assert len(live_db.scalars(select(TwinChunk).where(TwinChunk.source_id == source.id))) == 64
    assert len(live_db.scalars(select(TwinLearned).where(TwinLearned.source_id == source.id))) == 5


@requires_db
def test_the_eleventh_source_of_the_day_is_429_and_the_next_day_passes(live_db, client, sources_on, monkeypatch):
    expert = live_db.get(Expert, _seed(live_db))
    monkeypatch.setattr(processing, "spawn", lambda source_id, **kw: None)
    me = _sign(client, live_db.get(User, expert.user_id))
    for index in range(10):
        response = me.post("/api/me/expert/twin/sources",
                           json={"url": f"https://example.com/{index}", "role": "own"})
        assert response.status_code == 201
    blocked = me.post("/api/me/expert/twin/sources", json={"url": "https://example.com/11", "role": "own"})
    assert blocked.status_code == 429 and blocked.json()["detail"]["code"] == "twin_sources_budget"

    yesterday = datetime.now(UTC) - timedelta(days=1)
    live_db.sql("UPDATE twin_sources SET created_at = :at, updated_at = :at WHERE expert_id = :id",
                at=yesterday, id=expert.id)
    assert me.post("/api/me/expert/twin/sources",
                   json={"url": "https://example.com/12", "role": "own"}).status_code == 201
