"""The v2 twin engine (X03): profile card, retrieval, context and prompt.

Needs a real Postgres (the vector type and the per-expert queries); skips
unless NUDGES_TEST_DATABASE_URL points at a disposable database. Embeds with
the deterministic mock vector, so no test calls OpenAI.
"""
import json
import os
import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from llm_gateway.clients.embeddings import feature_hash_embedding
from wi_common.db.models import (
    Expert,
    ExpertSource,
    TwinChunk,
    TwinExample,
    TwinLearned,
    TwinProfileCard,
    TwinRule,
    TwinSource,
    User,
)
from wi_web_service.config import get_settings
from wi_web_service.expert_chats import twin
from wi_web_service.twin_training import card, context, llm, retrieve

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest_asyncio.fixture
async def db():
    from wi_common.db import models
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)  # this fixture TRUNCATEs users
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: models.Base.metadata.create_all(c))
        await conn.execute(text("TRUNCATE users, taxonomy_domains RESTART IDENTITY CASCADE"))
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


async def _seed(session: AsyncSession, *, first_name: str = "Rohan", **expert_fields) -> tuple[User, Expert]:
    suffix = uuid.uuid4().int % 10_000
    user = User(phone_number=f"+91982206{suffix:04d}", invite_code=uuid.uuid4().hex[:8])
    session.add(user)
    await session.flush()
    expert = Expert(user_id=user.id, market="IN", first_name=first_name,
                    profile={"headline": "Small-animal vet", "about": "I treat dogs and cats."},
                    about_you={"answer": "I have treated dogs for nine years.", "skipped": False},
                    **expert_fields)
    session.add(expert)
    await session.flush()
    session.add(ExpertSource(expert_id=expert.id, kind="resume", text="Rohan Raman, BVSc. Small-animal vet.",
                             extracted_at=datetime.now(UTC)))
    await session.flush()
    return user, expert


def _ctx(body: str = "My dog keeps shaking his head", *, new: bool = True) -> twin.TwinContext:
    return twin.TwinContext(
        "Rohan Expert", "Rohan", {"headline": "Small-animal vet"}, "", "", [], None, "ear pain",
        [twin.HistoryItem("user", body, new)],
    )


async def _source_with_chunk(session: AsyncSession, expert: Expert, text_: str, *, role: str = "own",
                             status: str = "active", title: str = "A source") -> TwinSource:
    source = TwinSource(expert_id=expert.id, kind="link", role=role, status=status, title=title,
                        url="https://example.com", fetched_at=datetime.now(UTC))
    session.add(source)
    await session.flush()
    session.add(TwinChunk(source_id=source.id, expert_id=expert.id, text=text_,
                          embedding=feature_hash_embedding(text_, dim=1536), position=0))
    await session.flush()
    return source


async def test_the_card_is_saved_and_rebuilt_only_when_its_inputs_change(db, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        first = await card.ensure_card(session, expert)
        row = await session.get(TwinProfileCard, expert.id)
        assert row is not None and row.text == first and row.inputs_hash
        assert await card.ensure_card(session, expert) == first
        assert first.startswith("Rohan") and "Small-animal vet" in first

        expert.profile = {"headline": "A different headline"}
        await session.flush()
        changed = await card.ensure_card(session, expert)
        assert changed != first and "A different headline" in changed
        [row] = (await session.execute(select(TwinProfileCard))).scalars()
        assert row.text == changed


class CardClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def acomplete(self, system, user_prompt, max_tokens=400, response_format=None, temperature=None):
        self.calls.append(system)
        return "CARD FROM THE MODEL"


async def test_the_card_uses_the_model_in_live_mode_and_caches_it(db, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    fake = CardClient()
    monkeypatch.setattr(llm, "chat_client", lambda user_id: fake)
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        first = await card.ensure_card(session, expert)
        assert first == "CARD FROM THE MODEL" and len(fake.calls) == 1
        assert await card.ensure_card(session, expert) == first and len(fake.calls) == 1
        expert.profile = {"headline": "Changed"}
        await session.flush()
        assert await card.ensure_card(session, expert) == "CARD FROM THE MODEL" and len(fake.calls) == 2


async def test_retrieval_returns_only_this_experts_active_sources(db, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")
    async with db() as session, session.begin():
        _, one = await _seed(session, first_name="Rohan")
        _, two = await _seed(session, first_name="Mira")
        mine = await _source_with_chunk(session, one, "ear pain in dogs", role="own")
        await _source_with_chunk(session, one, "a draft source", status="review")
        await _source_with_chunk(session, two, "ear pain in cats", role="own")

        found = await retrieve.search(session, one.id, "ear pain", user_id=one.user_id)
        assert found.embedding_ok is True
        assert [hit.source_id for hit in found.chunks] == [mine.id]


async def test_similar_examples_put_corrected_before_approved_and_picked(db, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        vector = feature_hash_embedding("is it urgent", dim=1536)
        for kind, origin in (("picked", "train_pick"), ("approved", "train_challenge"),
                             ("corrected", "chat_correct")):
            session.add(TwinExample(expert_id=expert.id, kind=kind, question="is it urgent", answer="yes",
                                    origin=origin, embedding=vector))
        await session.flush()
        found = await retrieve.search(session, expert.id, "is it urgent", user_id=expert.user_id)
        assert [hit.kind for hit in found.examples] == ["corrected", "approved", "picked"]


async def test_a_384_dim_embedding_means_no_search_and_no_error(db, monkeypatch):
    async def short_embedding(text_: str, user_id: uuid.UUID) -> list[float]:
        return [0.0] * 384

    monkeypatch.setattr(llm, "embed", short_embedding)
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        await _source_with_chunk(session, expert, "something")
        session.add(TwinRule(expert_id=expert.id, text="Always ask about the pet's age", origin="manual"))
        await session.flush()
        knowledge = await context.load(session, expert.id, _ctx())
        assert knowledge.embedding_ok is False
        assert knowledge.chunks == () and knowledge.examples == ()
        assert knowledge.card and knowledge.rules


async def test_the_context_caps_expert_rules_at_30(db, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        session.add_all([TwinRule(expert_id=expert.id, text=f"Rule {n}", origin="manual") for n in range(31)])
        await session.flush()
        knowledge = await context.load(session, expert.id, _ctx())
        assert len(knowledge.rules) == 30


async def test_retrieval_caps_chunks_at_6_and_examples_at_4(db, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        for n in range(7):
            await _source_with_chunk(session, expert, f"chunk {n}")
        vector = feature_hash_embedding("question", dim=1536)
        for n in range(5):
            session.add(TwinExample(expert_id=expert.id, kind="picked", question=f"question {n}", answer="a",
                                    origin="train_pick", embedding=vector))
        await session.flush()
        found = await retrieve.search(session, expert.id, "question", user_id=expert.user_id)
        assert len(found.chunks) == 6 and len(found.examples) == 4


async def test_the_context_block_has_everything_in_order_and_marks_references(db, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "mock")
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        own = await _source_with_chunk(session, expert, "own advice", role="own", title="My site")
        reference = await _source_with_chunk(session, expert, "reference advice", role="reference",
                                             title="A trusted author")
        session.add_all([
            TwinRule(expert_id=expert.id, text="Always ask about the pet's age", origin="manual"),
            TwinExample(expert_id=expert.id, kind="corrected", question="is it urgent",
                        answer="call today", origin="chat_correct",
                        embedding=feature_hash_embedding("is it urgent", dim=1536)),
            TwinLearned(source_id=own.id, text="A confirmed point", status="kept", position=0),
        ])
        await session.flush()
        knowledge = await context.load(session, expert.id, _ctx("is it urgent"))
        block = context.prompt_block(knowledge, "Rohan")
        assert (block.index("<profile_card>") < block.index("<expert_rules>")
                < block.index("<examples>") < block.index("<sources>"))
        assert "Always ask about the pet's age" in block and "call today" in block
        assert "From Rohan's own material:" in block and "own advice" in block
        assert "Material that Rohan follows (not their own words):" in block and "reference advice" in block
        assert own.id and reference.id


def test_the_v2_prompt_adds_grounding_and_the_training_block():
    knowledge = context.TrainingKnowledge("CARD", ("Always ask first",), (), (), True)
    v2 = twin.system_prompt(replace(_ctx(), training=knowledge), False)
    assert "<training>" in v2 and "CARD" in v2 and "Always ask first" in v2
    assert '"grounding"' in v2 and "used_source_ids" in v2
    assert "<training>" not in twin.system_prompt(_ctx(), False)
    assert "grounding" not in twin.system_prompt(_ctx(), False)


def test_parse_reply_reads_grounding_and_ignores_bad_fields():
    reply = twin.parse_reply(json.dumps({
        "text": "ok", "cannot_answer": False, "grounding": "sources", "used_source_ids": ["a", 2, "b"],
    }))
    assert reply.grounding == "sources" and reply.used_source_ids == ("a", "b")
    bad = twin.parse_reply(json.dumps({
        "text": "ok", "cannot_answer": False, "grounding": "nope", "used_source_ids": "x",
    }))
    assert bad.grounding == "general" and bad.used_source_ids == ()
