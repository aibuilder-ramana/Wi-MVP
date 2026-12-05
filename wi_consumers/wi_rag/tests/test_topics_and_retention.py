"""wi_rag/topics.py (category-constrained topic extraction, the category
cache, idempotent topic_links writes against a disposable Postgres) and
wi_rag/retention.py (the Gmail-content purge sweep and its loop)."""
import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from wi_common.db.models import TopicLink
from wi_rag import retention, topics

USER = uuid.uuid4()


# --- topics: category cache ---------------------------------------------------------

@pytest.fixture
def categories(monkeypatch):
    monkeypatch.setattr(topics, "_category_cache", {"categories": [], "fetched_at": 0.0})
    service = SimpleNamespace(initialize=AsyncMock(), known_topic_categories=AsyncMock(return_value=["Travel", "Finance"]))
    monkeypatch.setattr(topics, "get_graph_service", lambda: service)
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(topics.time, "monotonic", lambda: clock.now)
    return SimpleNamespace(service=service, clock=clock)


async def test_categories_are_cached_for_five_minutes(categories):
    assert await topics._known_categories(USER) == ["Travel", "Finance"]
    categories.clock.now += 299
    await topics._known_categories(USER)
    assert categories.service.known_topic_categories.await_count == 1
    categories.clock.now += 2
    await topics._known_categories(USER)
    assert categories.service.known_topic_categories.await_count == 2


async def test_an_empty_category_list_is_not_cached(categories):
    categories.service.known_topic_categories.return_value = []
    await topics._known_categories(USER)
    await topics._known_categories(USER)
    assert categories.service.known_topic_categories.await_count == 2


# --- topics: extraction -------------------------------------------------------------

@pytest.fixture
def llm(monkeypatch, fake_llm, categories):
    settings = SimpleNamespace(llm=SimpleNamespace(provider="openai", model="m", api_key="test-key", base_url=""))
    monkeypatch.setattr(topics, "get_settings", lambda: settings)
    monkeypatch.setattr(topics, "build_client", lambda *args, **_kwargs: fake_llm)
    return fake_llm


async def test_topics_are_kept_only_in_known_categories_and_deduped(llm):
    llm.script(json.dumps({"topics": [
        {"topic": " Air Travel ", "category": "Travel"},
        {"topic": "air travel", "category": "Travel"},      # same topic, different case
        {"topic": "Crypto", "category": "Speculation"},     # not a known category
        {"topic": "", "category": "Finance"},
        {"category": "Finance"},
        {"topic": "Tax", "category": "Finance"},
    ]}))
    assert await topics.extract_topics(USER, "Your flight to Lisbon") == [
        topics.ExtractedTopic("Air Travel", "Travel"), topics.ExtractedTopic("Tax", "Finance"),
    ]
    call = llm.calls[0]
    assert "Travel, Finance" in call.system and call.prompt == "Your flight to Lisbon"
    assert call.response_format == {"type": "json_object"} and call.temperature == 0.0


async def test_no_known_categories_means_no_llm_call(llm, categories):
    categories.service.known_topic_categories.return_value = []
    assert await topics.extract_topics(USER, "x") == []
    assert llm.calls == []


@pytest.mark.parametrize("reply", ["not json", '{"topics": null}', '{"topics": ["just a string"]}', "[]"])
async def test_unusable_output_is_no_topics(llm, reply):
    llm.script(reply)
    assert await topics.extract_topics(USER, "x") == []


async def test_a_provider_failure_is_no_topics(llm, caplog):
    llm.script(ConnectionError("down"))
    assert await topics.extract_topics(USER, "x") == []
    assert "extract_topics failed" in caplog.text


# --- topics: topic_links (Postgres) -------------------------------------------------

async def test_topic_links_are_written_once_per_item_and_topic(pg, monkeypatch):
    monkeypatch.setattr(topics, "db_manager", pg)
    user_id = await pg.user()
    connection_id = await pg.connection(user_id)
    when = datetime(2026, 10, 5, tzinfo=UTC)
    pairs = [("Air Travel", "Travel"), ("Tax", "Finance")]
    await topics.record_topic_links(user_id, connection_id, "gmail", "msg-1", when, pairs)
    await topics.record_topic_links(user_id, connection_id, "gmail", "msg-1", when, pairs)   # redelivery
    async with pg.session() as session:
        rows = (await session.execute(select(TopicLink).order_by(TopicLink.topic))).scalars().all()
    assert [(r.topic, r.category, r.raw_item_id, r.connector_type, r.occurred_at) for r in rows] == [
        ("Air Travel", "Travel", "msg-1", "gmail", when), ("Tax", "Finance", "msg-1", "gmail", when),
    ]


# --- retention ----------------------------------------------------------------------

@pytest.fixture
def ingestion_settings(monkeypatch):
    settings = SimpleNamespace(ingestion=SimpleNamespace(gmail_content_ttl_hours=24, retention_sweep_interval_seconds=0))
    monkeypatch.setattr(retention, "get_settings", lambda: settings)
    return settings


async def test_purge_cuts_off_at_the_ttl(monkeypatch, ingestion_settings):
    purge = AsyncMock(return_value=4)
    monkeypatch.setattr(retention, "get_graph_service", lambda: SimpleNamespace(purge_gmail_episode_content=purge))
    now = datetime(2026, 11, 2, 12, tzinfo=UTC)
    assert await retention.purge_expired_gmail_episodes(now) == 4
    purge.assert_awaited_once_with(now - timedelta(hours=24))


async def test_purge_defaults_to_now(monkeypatch, ingestion_settings):
    purge = AsyncMock(return_value=0)
    monkeypatch.setattr(retention, "get_graph_service", lambda: SimpleNamespace(purge_gmail_episode_content=purge))
    await retention.purge_expired_gmail_episodes()
    cutoff = purge.await_args.args[0]
    assert abs((datetime.now(UTC) - timedelta(hours=24) - cutoff).total_seconds()) < 5


async def test_the_sweep_survives_a_failure_and_stops_when_asked(monkeypatch, ingestion_settings, caplog):
    stop = asyncio.Event()
    outcomes = [RuntimeError("neo4j down"), 0, 3]

    async def sweep():
        outcome = outcomes.pop(0)
        if not outcomes:
            stop.set()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    caplog.set_level("INFO", logger="wi_rag.retention")
    monkeypatch.setattr(retention, "purge_expired_gmail_episodes", sweep)
    await asyncio.wait_for(retention.run(stop), timeout=5)
    assert outcomes == []
    assert "graph retention sweep failed" in caplog.text
    assert "purged content of 3 graph episodes" in caplog.text
    assert "purged content of 0" not in caplog.text


async def test_a_stopped_sweep_does_not_run(monkeypatch, ingestion_settings):
    stop = asyncio.Event()
    stop.set()
    sweep = AsyncMock()
    monkeypatch.setattr(retention, "purge_expired_gmail_episodes", sweep)
    await retention.run(stop)
    sweep.assert_not_awaited()
