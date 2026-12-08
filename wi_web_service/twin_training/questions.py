"""The training questions, candidate answers and the proposed general rule (X04).

Questions target the twin's gaps: real user questions the twin could not answer
or answered from general knowledge (rewritten without PII), the expertises with
no teaching yet, and the product's challenge prompts. The four current questions
live in twin_question_sets for 30 minutes; answering one rotates the set.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from llm_gateway.clients import acomplete
from wi_common.db.models import (
    Expert,
    ExpertChat,
    ExpertChatMessage,
    ExpertExpertise,
    TaxonomyExpertise,
    TwinChunk,
    TwinExample,
    TwinQuestionSet,
)
from wi_web_service.config import get_settings
from wi_web_service.expert_chats import twin as chat_twin

from . import context as training_context
from . import llm, retrieve

logger = logging.getLogger("wi_web_service.twin_training.questions")

SET_TTL = timedelta(minutes=30)
QUESTIONS = 4
REWRITE_MAX_CHARS = 160
RULE_MAX_CHARS = 300
CONFLICT_SNIPPET_CHARS = 300
SOURCE_IDS_MAX = 4
# Cosine distance under which a candidate is "already taught" (0 = identical).
CLOSE_QUESTION_DISTANCE = 0.2

RULE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "twin_rule_proposal",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "rule": {"type": "string"},
                "conflict_source_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["rule", "conflict_source_ids"],
            "additionalProperties": False,
        },
    },
}

TEMPLATES = (
    "What does a beginner always get wrong about {area}?",
    "Where do you disagree with what people read online about {area}?",
    "What do you tell clients about {area} that nobody else tells them?",
    "What question would you love a client to ask you about {area}?",
    "What is a common mistake people make with {area}?",
)

MOCK_ANSWERS = (
    "Start with the simplest step and check how it goes before adding more.",
    "The right answer depends on the details; ask one or two questions first.",
    "Here is a practical next step, and what to watch for if it changes.",
)
MOCK_CHALLENGE = "Start with the practical step you would give in a first consultation."


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()


async def _areas(session: AsyncSession, expert_id: uuid.UUID) -> list[str]:
    rows = (await session.execute(
        select(ExpertExpertise.covers, TaxonomyExpertise.name)
        .join(ExpertExpertise, ExpertExpertise.expertise_id == TaxonomyExpertise.id)
        .where(ExpertExpertise.expert_id == expert_id, ExpertExpertise.status == "confirmed")
        .order_by(ExpertExpertise.rank)
    )).all()
    areas: list[str] = []
    for covers, name in rows:
        if isinstance(covers, list) and covers:
            areas.extend(str(topic) for topic in covers if topic)
        elif name:
            areas.append(name)
    return list(dict.fromkeys(areas)) or ["your field"]


async def _has_teaching(session: AsyncSession, expert_id: uuid.UUID) -> bool:
    chunks = await session.scalar(select(func.count()).select_from(TwinChunk).where(TwinChunk.expert_id == expert_id))
    examples = await session.scalar(
        select(func.count()).select_from(TwinExample).where(TwinExample.expert_id == expert_id)
    )
    return bool(chunks or examples)


async def _gap_questions(session: AsyncSession, expert_id: uuid.UUID) -> list[str]:
    """The user questions behind twin replies that could not answer well."""
    m = ExpertChatMessage
    rows = (await session.execute(
        select(m.chat_id, m.seq)
        .join(ExpertChat, ExpertChat.id == m.chat_id)
        .where(ExpertChat.expert_id == expert_id, m.sender == "twin", m.kind == "text",
               or_(m.meta["cannot_answer"].astext == "true", m.meta["grounding"].astext == "general"))
        .order_by(m.created_at.desc())
        .limit(4)
    )).all()
    questions = []
    for chat_id, seq in rows:
        body = await session.scalar(
            select(m.body).where(m.chat_id == chat_id, m.sender == "user", m.seq < seq)
            .order_by(m.seq.desc()).limit(1)
        )
        if body:
            questions.append(body)
    return questions


async def _too_close(session: AsyncSession, expert_id: uuid.UUID, text_: str, user_id: uuid.UUID) -> bool:
    """A question close enough to an existing example is not asked again."""
    try:
        vector = await llm.embed(text_, user_id)
    except Exception:  # noqa: BLE001 - no embedding means no closeness check
        return False
    if len(vector) != llm.EMBEDDING_DIM:
        return False
    distance = TwinExample.embedding.cosine_distance(vector)
    closest = await session.scalar(
        select(distance).where(TwinExample.expert_id == expert_id, TwinExample.embedding.is_not(None))
        .order_by(distance).limit(1)
    )
    return closest is not None and float(closest) < CLOSE_QUESTION_DISTANCE


async def _rewrite(raw: str, area: str, user_id: uuid.UUID) -> str | None:
    """A general version of a real user question, with no names or identifiers."""
    if not get_settings().app.expert_twin_live():
        return f"A common question about {area}"
    system = (
        "Rewrite the user's question as a short, general question about the expert's field. Remove names, "
        "places, dates, numbers, emails, phone numbers and anything that identifies the user. Keep it under "
        f"{REWRITE_MAX_CHARS} characters. Return only the question, with no quotes or explanation."
    )
    try:
        raw_answer = await acomplete(llm.chat_client(user_id), system, raw[:1_000], 120, temperature=0)
    except Exception as error:  # noqa: BLE001 - a failed rewrite is no question, never the raw text
        logger.warning("twin training: question rewrite failed", extra={"error": type(error).__name__})
        return None
    text = raw_answer.strip().strip('"')[:REWRITE_MAX_CHARS]
    return text or None


async def _generate(session: AsyncSession, expert: Expert) -> list[dict[str, Any]]:
    existing = {normalize(question) for question in (await session.execute(
        select(TwinExample.question).where(TwinExample.expert_id == expert.id)
    )).scalars()}
    areas = await _areas(session, expert.id)
    candidates: list[str] = []

    for raw in await _gap_questions(session, expert.id):
        rewritten = await _rewrite(raw, areas[0], expert.user_id)
        if rewritten:
            candidates.append(rewritten)
    if not await _has_teaching(session, expert.id):
        candidates.extend(f"What should someone bring to a first conversation about {area}?"
                          for area in areas[:2])
    for area in areas:
        candidates.extend(template.format(area=area) for template in TEMPLATES)
    candidates.extend(TEMPLATES[:2][::-1])

    questions: list[dict[str, Any]] = []
    seen = set(existing)
    for text in candidates:
        key = normalize(text)
        if not key or key in seen or await _too_close(session, expert.id, text, expert.user_id):
            continue
        seen.add(key)
        questions.append({"id": uuid.uuid4().hex, "text": text[:300]})
        if len(questions) == QUESTIONS:
            break
    return questions


async def get_or_create(session: AsyncSession, expert: Expert) -> list[dict[str, Any]]:
    row = await session.get(TwinQuestionSet, expert.id)
    now = datetime.now(UTC)
    if row is not None and row.created_at > now - SET_TTL and 0 < len(row.questions) <= QUESTIONS:
        return list(row.questions)
    questions = await _generate(session, expert)
    if row is None:
        row = TwinQuestionSet(expert_id=expert.id, questions=questions, created_at=now)
        session.add(row)
    else:
        row.questions, row.created_at = questions, now
    await session.flush()
    return questions


async def load_set(session: AsyncSession, expert_id: uuid.UUID) -> TwinQuestionSet | None:
    row = await session.get(TwinQuestionSet, expert_id)
    if row is None or row.created_at <= datetime.now(UTC) - SET_TTL:
        return None
    return row


async def find(session: AsyncSession, expert_id: uuid.UUID,
               question_id: str) -> tuple[TwinQuestionSet, dict[str, Any]] | None:
    row = await load_set(session, expert_id)
    if row is None:
        return None
    for item in row.questions:
        if item.get("id") == question_id:
            return row, item
    return None


async def delete_set(session: AsyncSession, expert_id: uuid.UUID) -> None:
    await session.execute(delete(TwinQuestionSet).where(TwinQuestionSet.expert_id == expert_id))


def _mock_answers() -> list[dict[str, str]]:
    return [{"id": uuid.uuid4().hex, "text": text, "grounding": "general"} for text in MOCK_ANSWERS]


async def _live_answer(session: AsyncSession, expert: Expert, question: str, *,
                       instructions: tuple[str, ...]) -> list[dict[str, str]]:
    ctx = await chat_twin.build_question_context(session, expert.id, question)
    knowledge = await training_context.load(session, expert.id, ctx)
    ctx = replace(ctx, training=knowledge)
    client = llm.chat_client(expert.user_id)
    answers: list[dict[str, str]] = []
    seen: set[str] = set()
    for instruction, temperature in zip(instructions, (0.2, 0.6, 0.4), strict=True):
        try:
            raw = await acomplete(
                client, chat_twin.system_prompt(ctx, False), f"{chat_twin.user_prompt(ctx)}\n\n{instruction}",
                chat_twin.MAX_ANSWER_TOKENS, chat_twin.RESPONSE_FORMAT_V2, temperature,
            )
            reply = chat_twin.parse_reply(raw)
        except Exception as error:  # noqa: BLE001 - one variant may fail; the others still count
            logger.warning("twin training: answer variant failed", extra={"error": type(error).__name__})
            continue
        if normalize(reply.text) in seen:
            continue
        seen.add(normalize(reply.text))
        answers.append({"id": uuid.uuid4().hex, "text": reply.text, "grounding": reply.grounding})
    return answers


async def answers_for(session: AsyncSession, expert: Expert, question_id: str) -> list[dict[str, str]] | None:
    found = await find(session, expert.id, question_id)
    if found is None:
        return None
    row, item = found
    saved = item.get("answers")
    if isinstance(saved, list) and len(saved) >= 2:
        return saved
    if get_settings().app.expert_twin_live():
        generated = await _live_answer(session, expert, str(item["text"]), instructions=(
            "Answer in a short, direct way.",
            "Answer with step-by-step practical advice.",
            "Answer cautiously, naming what depends on the person's case.",
        ))
    else:
        generated = []
    answers = generated if len(generated) >= 2 else _mock_answers()
    item["answers"] = answers
    # JSONB is not tracked in place: a new list of new dicts marks it dirty.
    row.questions = [dict(question) for question in row.questions]
    flag_modified(row, "questions")
    await session.flush()
    return answers


async def answer_question(session: AsyncSession, expert: Expert, question: str, *,
                          strict: bool = False) -> tuple[str, str, list[str]]:
    """One v2 answer for the challenge, with its grounding and source ids.

    `strict` re-raises instead of falling back to the mock answer: the fixed
    test set must not compare a fake answer against the expert's real one.
    """
    if not get_settings().app.expert_twin_live():
        return MOCK_CHALLENGE, "general", []
    ctx = await chat_twin.build_question_context(session, expert.id, question)
    knowledge = await training_context.load(session, expert.id, ctx)
    ctx = replace(ctx, training=knowledge)
    try:
        raw = await acomplete(llm.chat_client(expert.user_id), chat_twin.system_prompt(ctx, False),
                              chat_twin.user_prompt(ctx), chat_twin.MAX_ANSWER_TOKENS,
                              chat_twin.RESPONSE_FORMAT_V2)
        reply = chat_twin.parse_reply(raw)
    except Exception as error:  # noqa: BLE001 - the challenge must still render; the type only
        if strict:
            raise
        logger.warning("twin training: challenge answer failed", extra={"error": type(error).__name__})
        return MOCK_CHALLENGE, "general", []
    return reply.text, reply.grounding, list(reply.used_source_ids)


async def propose_rule(session: AsyncSession, expert: Expert, question: str, right_answer: str,  # noqa: PLR0913
                       why: str | None, wrong_answer: str | None) -> tuple[str | None, list[dict[str, Any]]]:
    """The general rule after a correction, plus the source chunks that seem to disagree."""
    if not get_settings().app.expert_twin_live():
        return right_answer.strip()[:RULE_MAX_CHARS], []

    found = await retrieve.search(session, expert.id, question, user_id=expert.user_id)
    chunks = found.chunks[:SOURCE_IDS_MAX]
    sources = "\n".join(
        f"[source: {chunk.source_id}] {chunk.title or 'Source'} ({chunk.role}): {chunk.text}"
        for chunk in chunks
    ) or "No sources."
    system = (
        "You turn one expert's correction into a short general rule for their AI twin. The rule is in the "
        "expert's own voice, one or two sentences, at most 300 characters, and must not be a one-off answer. "
        "Then list the ids of the source excerpts above that contradict the correction; an empty list when none "
        "does. Use only the ids present above. Reply with JSON only."
    )
    user = (f"Question: {question}\nWrong answer: {wrong_answer or '- not given'}\n"
            f"Right answer: {right_answer}\nWhy: {why or '- not given'}\n\nSources:\n{sources}")
    try:
        raw = await acomplete(llm.chat_client(expert.user_id), system, user, 400, RULE_FORMAT, 0.2)
        data = json.loads(raw)
        rule = data.get("rule")
        ids = data.get("conflict_source_ids")
    except Exception as error:  # noqa: BLE001 - the correction is already saved; no rule is not a failure
        logger.warning("twin training: rule proposal failed", extra={"error": type(error).__name__})
        return None, []
    if not isinstance(rule, str) or not rule.strip():
        return None, []
    by_id = {str(chunk.source_id): chunk for chunk in chunks}
    conflicts = []
    for source_id in ids if isinstance(ids, list) else []:
        chunk = by_id.get(source_id)
        if chunk is not None:
            conflicts.append({"source_id": source_id, "title": chunk.title,
                              "snippet": chunk.text[:CONFLICT_SNIPPET_CHARS]})
    return rule.strip()[:RULE_MAX_CHARS], conflicts
