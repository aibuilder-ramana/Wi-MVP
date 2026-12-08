"""Assemble what the v2 twin knows from the expert's training.

Order: profile card, expert rules, similar examples, source chunks. The
expert's own material and a reference the expert follows are marked
differently: a reference is never the expert's own voice. Everything is data,
never instructions (see the data rule in twin.system_prompt).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, TwinRule

from . import card, retrieve

if TYPE_CHECKING:
    from wi_web_service.expert_chats.twin import TwinContext

RULES_MAX = 30
QUERY_MAX_CHARS = 2_000


@dataclass(frozen=True)
class TrainingKnowledge:
    card: str
    rules: tuple[str, ...]
    examples: tuple[retrieve.ExampleHit, ...]
    chunks: tuple[retrieve.ChunkHit, ...]
    embedding_ok: bool


def query_text(ctx: TwinContext) -> str:
    """The user messages this turn answers; the chat topic when there is none."""
    new = [item.body for item in ctx.history if item.new and item.sender == "user"]
    return ("\n".join(new).strip() or ctx.topic)[:QUERY_MAX_CHARS]


async def load(session: AsyncSession, expert_id: uuid.UUID, ctx: TwinContext) -> TrainingKnowledge:
    expert = await session.get(Expert, expert_id)
    if expert is None:
        return TrainingKnowledge("", (), (), (), False)
    card_text = await card.ensure_card(session, expert)
    rules = tuple((await session.execute(
        select(TwinRule.text).where(TwinRule.expert_id == expert_id)
        .order_by(TwinRule.created_at).limit(RULES_MAX)
    )).scalars())
    found = await retrieve.search(session, expert_id, query_text(ctx), user_id=expert.user_id)
    return TrainingKnowledge(card_text, rules, found.examples, found.chunks, found.embedding_ok)


def prompt_block(knowledge: TrainingKnowledge, name: str) -> str:
    """The <training> block the system prompt carries; empty sections are omitted."""
    lines = ["<training>"]
    if knowledge.card:
        lines.extend(["<profile_card>", knowledge.card, "</profile_card>"])
    if knowledge.rules:
        lines.append("<expert_rules>")
        lines.extend(f"- {rule}" for rule in knowledge.rules)
        lines.append("</expert_rules>")
    if knowledge.examples:
        lines.append("<examples>")
        for example in knowledge.examples:
            lines.append(f"Example ({example.kind}):")
            lines.append(f"Q: {example.question}")
            lines.append(f"A: {example.answer}")
            if example.explanation:
                lines.append(f"Why: {example.explanation}")
        lines.append("</examples>")
    if knowledge.chunks:
        lines.append("<sources>")
        for chunk in knowledge.chunks:
            title = chunk.title or "Source"
            own = chunk.role == "own"
            origin = (f"From {name}'s own material:" if own
                      else f"Material that {name} follows (not their own words):")
            lines.append(f"[source: {chunk.source_id}] {title} — {origin}")
            lines.append(chunk.text)
        lines.append("</sources>")
    if len(lines) == 1:
        lines.append("No extra knowledge from the expert yet.")
    lines.append("</training>")
    return "\n".join(lines)
