"""The twin source API and background processing (X07a/b). Mock model, no web."""
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from wi_common.db.models import Expert, TwinChunk, TwinLearned, TwinSource, User
from wi_common.db.session import db_manager
from wi_common.tests.test_expert_chats_open import _seed
from wi_common.tests.test_web_live_db import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_web_service.config import get_settings
from wi_web_service.expert_onboarding import resume
from wi_web_service.twin_training import extract, processing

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
