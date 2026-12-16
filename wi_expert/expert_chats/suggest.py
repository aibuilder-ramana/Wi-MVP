"""The expert card under an answer in the website chat (wi_common.security.gate).

A recommendation opens the conversation: the user's chat with that expert is
created (or, when the same expert was recommended for another problem, reused:
one chat per user and expert) with the user's question as its message, so the
expert sees what it is about. The user's Experts list is these chats.

    POST /internal/experts/suggest       after Wi answered a member: the one listed expert who fits, or null
    GET  /internal/experts/suggestions   the cards already shown to this member (for the history)

Only experts of the directory (EXPERT_DIRECTORY_IDS, directory.py) are ever
suggested, and only when one small model call (EXPERT_MATCH, under the daily
LLM budget) says one clearly fits the question; small talk, tasks and
questions outside their topics get no card. A pick is kept against the
answer's digest (never its text), so the card is still there after a reload.
Called by wi-web-service with the service token and the member's id, not
forwarded by the gate. Never log the question or the answer.
"""
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.clients import LLMClient, acomplete, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import Expert, ExpertChat, ExpertSuggestion, User
from wi_common.db.session import db_manager
from wi_common.security.gate import (
    EXPERT_SUGGEST_PATH,
    EXPERT_SUGGESTIONS_PATH,
    ExpertCard,
    ExpertCards,
    SuggestRequest,
    answer_digest,
)
from wi_expert.config import get_settings

from ..auth import CurrentUser
from . import service
from .directory import directory_ids
from .expert_profile import profile_of
from .schemas import ExpertProfileOut

logger = logging.getLogger("wi_expert.expert_chats.suggest")

router = APIRouter(tags=["expert-suggest"])

MAX_OUTPUT_TOKENS = 120
MAX_CARDS = 100

_PROMPT = """Wi, a personal assistant, just answered a user's message. Below are the experts the user can chat with and book on Wi. Pick the ONE expert whose topics clearly fit the user's own problem, so Wi can show them under its answer - or none.
Pick an expert only when the message is about the user's own problem in that expert's area (their health, body, habits, money, career...) and talking to that expert would really help. Pick none for small talk, greetings, tasks for Wi (emails, reminders, calendar, bookings), general facts, and anything outside the listed topics. When in doubt, pick none.
"reason": one short line to the user, at most 18 words, saying why this expert fits their problem (e.g. "Treats desk-related back pain every week, and you can chat with her free tonight."); empty when none.
Return JSON {"pick": <the expert's number, or 0 for none>, "reason": "..."}."""

_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {"name": "expert_pick", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["pick", "reason"],
        "properties": {"pick": {"type": "integer"}, "reason": {"type": "string"}},
    }},
}


@dataclass(frozen=True)
class Candidate:
    expert: Expert
    profile: ExpertProfileOut


def _client(user_id: uuid.UUID) -> LLMClient:
    """The fast model of the expert server (EXPERT_LLM_MODEL), billed as expert matching."""
    cfg = get_data_access_settings().llm
    app = get_settings().app
    usage = LLMUsage(Feature.EXPERT_MATCH, user_id)
    if cfg.provider == "openai" and app.expert_llm_model:
        return build_client(cfg.provider, app.expert_llm_model, cfg.api_key, cfg.base_url, usage=usage,
                            reasoning_effort=app.expert_llm_reasoning_effort or None)
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)


def _describe(index: int, c: Candidate) -> str:
    p = c.profile
    topics = ", ".join(x.name for x in p.expertises) or "-"
    return f"{index}. {p.name} - {p.headline or ''}. Topics: {topics}. About: {(p.about or '')[:300]}"


async def pick(question: str, answer: str, candidates: list[Candidate], *, user_id: uuid.UUID) -> tuple[int, str]:
    """(1-based index, reason), or (0, "") for none. Any failure is none: a
    missing card never costs the user their answer."""
    listing = "\n".join(_describe(i, c) for i, c in enumerate(candidates, start=1))
    prompt = (f"The user's message: \"{question[:1500]}\"\nWi's answer (start): \"{answer[:1500]}\"\n\n"
              f"Experts:\n{listing}")
    try:
        data = json.loads(await acomplete(_client(user_id), _PROMPT, prompt, MAX_OUTPUT_TOKENS, _FORMAT, 0.0))
        index, reason = int(data.get("pick") or 0), str(data.get("reason") or "").strip()
    except Exception:  # noqa: BLE001 - provider, budget or JSON failure: no card
        logger.warning("expert pick failed - no card", exc_info=True, extra={"user_id": str(user_id)})
        return 0, ""
    return (index, reason[:300]) if 1 <= index <= len(candidates) else (0, "")


async def _candidates(session: AsyncSession, user: User) -> list[Candidate]:
    out: list[Candidate] = []
    for expert_id in directory_ids():
        expert = await session.get(Expert, expert_id)
        if expert is None or expert.lifecycle == "onboarding" or expert.blocked_reason is not None:
            continue
        if expert.user_id == user.id:
            continue
        out.append(Candidate(expert, await profile_of(session, expert)))
    return out


def _card(c: Candidate, reason: str, digest: str, chat_id: uuid.UUID | None = None) -> ExpertCard:
    first = c.profile.offerings[0] if c.profile.offerings else None
    return ExpertCard(
        expert_id=c.expert.id, name=c.profile.name, first_name=c.profile.first_name, headline=c.profile.headline,
        initials=c.profile.avatar.initials, reason=reason, price=first.price if first else None,
        duration_minutes=first.duration_minutes if first else None, answer_digest=digest, chat_id=chat_id,
    )


@router.post(EXPERT_SUGGEST_PATH, response_model=ExpertCard | None)
async def suggest(body: SuggestRequest, user: User = CurrentUser) -> ExpertCard | None:
    if not get_settings().app.expert_chats_enabled or not body.question.strip() or not body.answer.strip():
        return None
    async with db_manager.session() as session:
        candidates = await _candidates(session, user)
    if not candidates:
        return None
    index, reason = await pick(body.question, body.answer, candidates, user_id=user.id)
    if index == 0:
        return None
    chosen, digest = candidates[index - 1], answer_digest(body.answer)
    async with db_manager.session() as session:
        inserted = await session.execute(
            insert(ExpertSuggestion)
            .values(id=uuid.uuid4(), user_id=user.id, expert_id=chosen.expert.id, answer_digest=digest, reason=reason)
            .on_conflict_do_nothing(constraint="uq_expert_suggestions_user_answer")
            .returning(ExpertSuggestion.id)
        )
        fresh = inserted.scalar_one_or_none() is not None
        opened = None
        if fresh:
            # The chat, with the question that led here, prepared but HELD: the expert
            # sees nothing until the person opens it (service.release_held). Owner,
            # 2026-12-15: a card must never share the question with an expert by itself.
            try:
                opened = await service.open_chat_with_message(session, user.id, chosen.expert.id, body.question,
                                                              held=True)
            except service.OpenChatError as error:
                logger.warning("expert chat not opened", extra={"code": error.code, "expert_id": str(chosen.expert.id)})
        chat_id = opened.chat.id if opened else (await session.execute(
            select(ExpertChat.id).where(ExpertChat.user_id == user.id, ExpertChat.expert_id == chosen.expert.id)
        )).scalar_one_or_none()
    logger.info("expert suggested", extra={"user_id": str(user.id), "expert_id": str(chosen.expert.id)})
    return _card(chosen, reason, digest, chat_id)


@router.get(EXPERT_SUGGESTIONS_PATH, response_model=ExpertCards)
async def suggestions(user: User = CurrentUser) -> ExpertCards:
    """The member's recent cards, newest first; experts no longer listed drop out."""
    if not get_settings().app.expert_chats_enabled:
        return ExpertCards(cards=[])
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(ExpertSuggestion).where(ExpertSuggestion.user_id == user.id)
            .order_by(ExpertSuggestion.created_at.desc()).limit(MAX_CARDS)
        )).scalars().all()
        listed = {c.expert.id: c for c in await _candidates(session, user)}
        chats = {expert_id: chat_id for expert_id, chat_id in (await session.execute(
            select(ExpertChat.expert_id, ExpertChat.id).where(ExpertChat.user_id == user.id)
        )).all()}
    return ExpertCards(cards=[_card(listed[r.expert_id], r.reason, r.answer_digest, chats.get(r.expert_id))
                              for r in rows if r.expert_id in listed])
