"""The expert's training chain, end to end (X13).

A real Postgres holds the correction, the model proposes the general rule,
the expert confirms it, and the twin's next context carries both. Faked only
at the outside edges: the chat model (the rule and the card) and the
embeddings. No OpenAI call.
"""
import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from wi_common.db.models import Base, Expert, ExpertSource, TwinRule, User
from wi_web_service.config import get_settings
from wi_web_service.expert_chats import twin
from wi_web_service.twin_training import card, examples, llm, questions
from wi_web_service.twin_training import context as training_context

from .conftest import db  # noqa: F401 - fixture

pytestmark = pytest.mark.asyncio

# Every text gets the same vector: retrieval returns the only example, which
# is what this chain test needs (the ranking rules have their own tests).
VECTOR = [0.01] * 1536
RULE = "When a dog has ear pain, see a vet the same day."


async def _fake_embed(text: str, user_id: uuid.UUID) -> list[float]:
    return VECTOR


async def _fake_rule(client, system, user, *args, **kwargs):
    return f'{{"rule": "{RULE}", "conflict_source_ids": []}}'


async def _fake_card(client, system, user, *args, **kwargs):
    return "Priya Raman, small-animal veterinarian with nine years in practice."


@pytest.mark.asyncio
async def test_a_correction_becomes_the_rule_the_twin_uses(db, monkeypatch):
    async with db.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("TRUNCATE users, taxonomy_domains RESTART IDENTITY CASCADE"))
    monkeypatch.setattr(get_settings().app, "expert_twin_mode", "live")
    monkeypatch.setattr(llm, "embed", _fake_embed)
    monkeypatch.setattr(questions, "acomplete", _fake_rule)
    monkeypatch.setattr(card, "acomplete", _fake_card)

    async with db.session() as session:
        user = User(phone_number="+919822061234", invite_code="X13E2E", name="Priya Raman")
        session.add(user)
        await session.flush()
        expert = Expert(
            user_id=user.id, market="IN", first_name="Priya", last_name="Raman",
            profile={"headline": "Small-animal veterinarian"}, about_you={"answer": "Nine years with dogs."},
        )
        session.add(expert)
        await session.flush()
        session.add(ExpertSource(expert_id=expert.id, kind="resume", text="Priya Raman, BVSc.",
                                 extracted_at=datetime.now(UTC)))
        await session.flush()

        # 1. The expert corrects a real answer; the API saves it first (D25).
        example, created = await examples.save(
            session, expert, kind="corrected",
            question="My dog keeps shaking his head. Is it urgent?",
            answer="Yes: if there is pain or a head tilt, see a vet today.",
            explanation="Ear pain can be an infection.", origin="chat_correct",
            request_key="x13-correction",
        )
        assert created and example.embedding == VECTOR

        # 2. The model proposes the general rule; the expert confirms it.
        rule, conflicts = await questions.propose_rule(
            session, expert, example.question, example.answer, example.explanation, "Wait and see.",
        )
        assert rule == RULE and conflicts == []
        session.add(TwinRule(expert_id=expert.id, text=rule, origin="from_correction", example_id=example.id))
        await session.flush()

        # 3. A later, similar question and the v2 context the twin sends to the model.
        ctx = twin.TwinContext(
            expert_name="Priya Raman", first_name="Priya", profile=expert.profile or {}, about_you="",
            source="", expertises=[], chat_expertise="Veterinarian", topic="ear pain",
            history=[twin.HistoryItem("user", "My other dog is shaking his head too. Should I wait?", True)],
        )
        knowledge = await training_context.load(session, expert.id, ctx)
        ctx = replace(ctx, training=knowledge)
        prompt = twin.system_prompt(ctx, False)

    assert RULE in prompt
    assert "Yes: if there is pain or a head tilt, see a vet today." in prompt
    assert "<training>" in prompt and "<expert_rules>" in prompt and "<examples>" in prompt
    assert "Priya Raman, small-animal veterinarian" in prompt
