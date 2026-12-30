"""The expert card under an answer in the website chat (wi_common.security.gate).

A recommendation opens the conversation: the user's chat with that expert is
created (or, when the same expert was recommended for another problem, reused:
one chat per user and expert) with a short summary of what the user asked Wi
as its message, written as the user (owner, 2026-12-29: not the rebuilt
question with Wi's questions and "Their answers: ..."), so the expert sees what
it is about. The same ranking call writes it; without one, the question. The user's Experts list is these chats.

    POST /internal/experts/suggest       after Wi answered a member: the one listed expert who fits, or null
    POST /internal/experts/match         the ChatGPT / Claude connector: the listed expert who fits, or null -
                                         also before sign-in; nothing kept, no chat opened (EXPERT_MATCH_PATH)
    GET  /internal/experts/suggestions   the cards already shown to this member (for the history)

Every finished, unblocked expert is eligible, real or dummy. One small model
call (EXPERT_MATCH, under the daily LLM budget) ranks up to three with a
fit score; the best real expert at or above EXPERT_MATCH_MIN_FIT is shown, a
demo expert only when no real one fits; small talk, tasks and questions outside their topics
get no card. A pick is kept against the answer's digest (never its text), so
the card is still there after a reload.
Called by wi-web-service with the service token and the member's id, not
forwarded by the gate. Never log the question or the answer.
"""
import json
import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.clients import LLMClient, acomplete, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import Expert, ExpertChat, ExpertConsultation, ExpertSuggestion, User
from wi_common.db.session import db_manager
from wi_common.security.gate import (
    EXPERT_MATCH_PATH,
    EXPERT_SUGGEST_PATH,
    EXPERT_SUGGESTIONS_PATH,
    ExpertCard,
    ExpertCards,
    ExpertMatch,
    MatchRequest,
    SuggestRequest,
    answer_digest,
)
from wi_expert.config import get_settings

from ..auth import CurrentUser, get_signed_in_user_or_none
from . import match_doc, service
from .expert_profile import profile_of
from .schemas import ExpertProfileOut

logger = logging.getLogger("wi_expert.expert_chats.suggest")

router = APIRouter(tags=["expert-suggest"])

MAX_OUTPUT_TOKENS = 500   # up to three ranked experts with a reason each, and the brief
MAX_CARDS = 100

_PROMPT = """Wi, a personal assistant, just answered a user's message. Below are the experts the user can chat with and book on Wi. Rank up to THREE experts whose experience clearly fits the user's own situation, so Wi can show the best one under its answer - or none.
An expert fits when the user is dealing with something in that expert's area - their health, money, legal or tax matters, career, their business, product or technology decisions - and talking to that person would really help beyond Wi's answer.
The expert's description must directly support the user's specific problem. A nearby profession or a broad shared word is not enough: tax or accounting compliance does not make someone a lawyer for property or family matters; fitness coaching is not medical treatment; security compliance is not legal advice. If no listed expert directly covers the problem, rank nobody.
Rank none for small talk, greetings, tasks for Wi (emails, reminders, calendar, bookings), simple facts, and anything outside the listed topics. When in doubt, leave an expert out.
"fit": how well this expert fits, 0 to 1 (0.9 = clearly the right person; 0.6 = a reasonable fit; below 0.5 = leave out).
"reason": one short line to the user, at most 18 words, saying why this expert fits their problem (e.g. "Has led production AI platforms at trading firms - exactly the scale you're building for.").
"brief": when you rank anyone, what the user wants from the expert, as the user would write it to them - first person, 1 to 3 short sentences: their question and the details they gave, including their answers to Wi's questions (e.g. "I'm planning a career change into security and platform engineering. I'm looking for specific resources to get started."). Plain words, no greeting; never Wi's questions or wording ("To get this right", "Answer whatever you can", "Their answers"), nothing from Wi's answer, no names, phone numbers or email addresses. Empty when you rank nobody.
Return JSON {"ranked": [{"pick": <the expert's number>, "fit": <0-1>, "reason": "..."}], "brief": "..."}, best first; an empty list for none."""

_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {"name": "expert_rank", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["ranked", "brief"],
        "properties": {"brief": {"type": "string"}, "ranked": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["pick", "fit", "reason"],
            "properties": {"pick": {"type": "integer"}, "fit": {"type": "number"}, "reason": {"type": "string"}},
        }}},
    }},
}
MAX_RANKED = 3


@dataclass(frozen=True)
class Candidate:
    expert: Expert
    profile: ExpertProfileOut
    # The expert's match document, only when it matches their current profile (match_doc.py).
    document: str | None = None


def _client(user_id: uuid.UUID | None) -> LLMClient:
    """The fast model of the expert server (EXPERT_LLM_MODEL), billed as expert matching."""
    cfg = get_data_access_settings().llm
    app = get_settings().app
    usage = LLMUsage(Feature.EXPERT_MATCH, user_id)
    if cfg.provider == "openai" and app.expert_llm_model:
        return build_client(cfg.provider, app.expert_llm_model, cfg.api_key, cfg.base_url, usage=usage,
                            reasoning_effort=app.expert_llm_reasoning_effort or None)
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)


def _describe(index: int, c: Candidate) -> str:
    """One expert for the model: their match document (match_doc.py) when it is
    current, else the headline, topics and the start of About."""
    p = c.profile
    if c.document:
        return f"{index}. {p.name} - {p.headline or ''}\n{c.document}"
    topics = ", ".join(x.name for x in p.expertises) or "-"
    return f"{index}. {p.name} - {p.headline or ''}. Topics: {topics}. About: {(p.about or '')[:300]}"


@dataclass(frozen=True)
class Pick:
    """The chosen expert (1-based index into the candidates) with its fit, or
    index 0 for none."""
    index: int = 0
    reason: str = ""
    fit: float | None = None
    # The model's whole ranking, (1-based index, fit), best first: for the test set's report.
    ranked: tuple[tuple[int, float], ...] = field(default=(), compare=False)
    # What the user asked, summed up as the user: the chat's first message ("" = the question).
    brief: str = field(default="", compare=False)


NONE = Pick()


def _ranked(data: Any, count: int) -> list[tuple[int, float, str]]:
    """The model's ranking, cleaned: valid numbers only, each once, best fit first."""
    seen: set[int] = set()
    out: list[tuple[int, float, str]] = []
    for item in (data.get("ranked") or [])[:MAX_RANKED] if isinstance(data, dict) else []:
        try:
            index, fit = int(item["pick"]), max(0.0, min(1.0, float(item["fit"])))
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= index <= count and index not in seen:
            seen.add(index)
            out.append((index, fit, str(item.get("reason") or "").strip()[:300]))
    return sorted(out, key=lambda r: -r[1])


MAX_BRIEF_CHARS = 600


def _brief(data: Any) -> str:
    """The model's summary for the expert, trimmed; "" when it gave none."""
    brief = data.get("brief") if isinstance(data, dict) else None
    return " ".join(brief.split())[:MAX_BRIEF_CHARS] if isinstance(brief, str) else ""


# A demo expert wins over a real one only when it fits clearly better than this (owner,
# 2026-12-20: 0.20, widened from 0.15 after the Codex review; a fixed "real at 0.75 always wins"
# rule was dropped - it let a 0.75 real expert beat a 1.00 demo one).
DEMO_MARGIN = 0.20


def choose(ranked: list[tuple[int, float, str]], candidates: list[Candidate], min_fit: float) -> tuple[Pick, bool]:
    """(the pick, whether it is a demo expert standing in). A real expert at or
    above `min_fit` wins (owner, 2026-12-19: a real tax notice went to the demo
    tax expert) unless a demo one fits clearly better (a bonus to invest is not
    an audit question: demo money expert 0.91, the chartered accountant 0.62)."""
    fitting = [r for r in ranked if r[1] >= min_fit]
    if not fitting:
        return NONE, False
    def demo(r: tuple[int, float, str]) -> bool:
        return bool(getattr(candidates[r[0] - 1].expert, "is_dummy", False))

    real = [r for r in fitting if not demo(r)]
    best = fitting[0]
    index, fit, reason = chosen = real[0] if real and real[0][1] >= best[1] - DEMO_MARGIN else best
    return Pick(index, reason, fit), demo(chosen)


async def pick(question: str, answer: str, candidates: list[Candidate], *, user_id: uuid.UUID | None,
               answer_label: str = "Wi's answer (start)") -> Pick:
    """The expert to show, or NONE. Any failure is none: a missing card never
    costs the user their answer. Logs the ranking (expert ids and fits, never
    the text) so matching can be measured."""
    if not candidates:
        return NONE
    listing = "\n\n".join(_describe(i, c) for i, c in enumerate(candidates, start=1))
    # The experts first, the same for every user and question, so the provider can cache that part
    # (owner, 2026-12-20); the question and answer last.
    prompt = (f"Experts:\n{listing}\n\n"
              f"The user's message: \"{question[:1500]}\"\n{answer_label}: \"{answer[:1500]}\"")
    try:
        data = json.loads(await acomplete(_client(user_id), _PROMPT, prompt, MAX_OUTPUT_TOKENS, _FORMAT, 0.0))
    except Exception:  # noqa: BLE001 - provider, budget or JSON failure: no card
        logger.warning("expert pick failed - no card", exc_info=True, extra={"user_id": str(user_id) if user_id else None})
        return NONE
    ranked = _ranked(data, len(candidates))
    chosen, stand_in = choose(ranked, candidates, get_settings().app.expert_match_min_fit)
    chosen = replace(chosen, ranked=tuple((i, fit) for i, fit, _ in ranked),
                     brief=_brief(data) if chosen.index else "")
    logger.info("expert match", extra={
        "user_id": str(user_id) if user_id else None, "candidates": len(candidates),
        "ranked": [[str(candidates[i - 1].expert.id), round(fit, 2)] for i, fit, _ in ranked],
        "picked": str(candidates[chosen.index - 1].expert.id) if chosen.index else None,
        "fit": chosen.fit, "demo_stand_in": stand_in,
    })
    return chosen


async def _candidates(session: AsyncSession, user: User | None) -> list[Candidate]:
    query = select(Expert).where(Expert.lifecycle != "onboarding", Expert.blocked_reason.is_(None))
    if user is not None:
        query = query.where(Expert.user_id != user.id)        # never yourself
    experts = (await session.execute(query.order_by(Expert.created_at, Expert.id))).scalars().all()
    listed, stale = [], []
    for expert in experts:
        profile = await profile_of(session, expert)
        # A document written from an older profile is never matched on (Codex review, 2026-12-20):
        # this match uses the current profile, and the document is rewritten in the background.
        current = not match_doc.is_stale(expert, profile)
        listed.append(Candidate(expert, profile, match_doc.stored_document(expert)[0] if current else None))
        if not current:
            stale.append(expert.id)
    match_doc.refresh_stale(stale)
    return listed


def _card(c: Candidate, reason: str, digest: str, chat_id: uuid.UUID | None = None,  # noqa: PLR0913 - one per card field
          booked_starts_at: datetime | None = None, suggestion_id: uuid.UUID | None = None) -> ExpertCard:
    first = c.profile.offerings[0] if c.profile.offerings else None
    return ExpertCard(
        expert_id=c.expert.id, name=c.profile.name, first_name=c.profile.first_name, headline=c.profile.headline,
        initials=c.profile.avatar.initials, reason=reason, price=first.price if first else None,
        duration_minutes=first.duration_minutes if first else None, answer_digest=digest, chat_id=chat_id,
        booked_starts_at=booked_starts_at, suggestion_id=suggestion_id,
    )


def _eligible(expert: Expert | None, user: User) -> bool:
    return (expert is not None and expert.lifecycle != "onboarding" and expert.blocked_reason is None
            and expert.user_id != user.id)


async def _cards_for(session: AsyncSession, user: User, rows: list[ExpertSuggestion]) -> list[ExpertCard]:
    """Stored cards as the chat shows them: only experts still eligible, each
    with the user's chat and the call booked from that very card (owner,
    2026-12-20: not any call in the shared chat). Loads only these experts."""
    if not rows:
        return []
    ids = {r.expert_id for r in rows}
    experts = {e.id: e for e in (await session.execute(select(Expert).where(Expert.id.in_(ids)))).scalars()}
    listed = {i: Candidate(e, await profile_of(session, e)) for i, e in experts.items() if _eligible(e, user)}
    chats = {expert_id: chat_id for expert_id, chat_id in (await session.execute(
        select(ExpertChat.expert_id, ExpertChat.id).where(ExpertChat.user_id == user.id, ExpertChat.expert_id.in_(ids))
    )).all()}
    booked = {suggestion_id: starts for suggestion_id, starts in (await session.execute(
        select(ExpertConsultation.suggestion_id, ExpertConsultation.starts_at)
        .where(ExpertConsultation.suggestion_id.in_([r.id for r in rows]), ExpertConsultation.status == "booked")
        .order_by(ExpertConsultation.created_at)
    )).all()}
    return [_card(listed[r.expert_id], r.reason, r.answer_digest, chats.get(r.expert_id), booked.get(r.id), r.id)
            for r in rows if r.expert_id in listed]


async def _stored(session: AsyncSession, user: User, digest: str) -> ExpertCard | None:
    row = (await session.execute(select(ExpertSuggestion).where(
        ExpertSuggestion.user_id == user.id, ExpertSuggestion.answer_digest == digest))).scalar_one_or_none()
    cards = await _cards_for(session, user, [row]) if row is not None else []
    return cards[0] if cards else None


@router.post(EXPERT_SUGGEST_PATH, response_model=ExpertCard | None)
async def suggest(body: SuggestRequest, user: User = CurrentUser) -> ExpertCard | None:
    """Idempotent per answer (owner, 2026-12-20): an answer that already has a
    card gets that card back with no model call; two requests racing both get
    the one that was saved, never a second model's pick."""
    if not get_settings().app.expert_chats_enabled or not body.question.strip() or not body.answer.strip():
        return None
    digest = answer_digest(body.answer)
    async with db_manager.session() as session:
        if (stored := await _stored(session, user, digest)) is not None:
            return stored
        candidates = await _candidates(session, user)
    if not candidates:
        return None
    found = await pick(body.question, body.answer, candidates, user_id=user.id)
    if not 1 <= found.index <= len(candidates):
        return None
    chosen, reason = candidates[found.index - 1], found.reason
    async with db_manager.session() as session:
        suggestion_id = (await session.execute(
            insert(ExpertSuggestion)
            .values(id=uuid.uuid4(), user_id=user.id, expert_id=chosen.expert.id, answer_digest=digest, reason=reason,
                    fit_score=found.fit)
            .on_conflict_do_nothing(constraint="uq_expert_suggestions_user_answer")
            .returning(ExpertSuggestion.id)
        )).scalar_one_or_none()
        if suggestion_id is None:
            # Another request saved this answer's card first: that one stands.
            return await _stored(session, user, digest)
        # The chat, with a summary of what led here, prepared but HELD: the expert
        # sees nothing until the person opens it (service.release_held). Owner,
        # 2026-12-15: a card must never share the question with an expert by itself.
        try:
            opened = await service.open_chat_with_message(session, user.id, chosen.expert.id, found.brief or body.question,
                                                          held=True)
        except service.OpenChatError as error:
            # Codex review, 2026-12-20: a card whose Chat can't open is never kept or shown. Raising
            # rolls the suggestion back; a 503 makes the caller show no card - not "no expert".
            logger.warning("expert chat not opened", extra={"code": error.code, "expert_id": str(chosen.expert.id)})
            raise HTTPException(status_code=503, detail="expert_chat_unavailable") from None
        row = await session.get(ExpertSuggestion, suggestion_id)
        if row is not None:
            row.held_message_id = opened.message.id
    logger.info("expert suggested", extra={"user_id": str(user.id), "expert_id": str(chosen.expert.id)})
    return _card(chosen, reason, digest, opened.chat.id, suggestion_id=suggestion_id)


@router.post(EXPERT_MATCH_PATH, response_model=ExpertMatch | None)
async def match(body: MatchRequest, request: Request) -> ExpertMatch | None:
    """The connector's expert (owner, 2026-12-29): the same matcher as the web chat's card, for a
    person who may not be signed in yet (the service token is still required, main.py). Only
    experts with a public page are offered: the card links there."""
    if not get_settings().app.expert_chats_enabled:
        return None
    user = await get_signed_in_user_or_none(request)
    async with db_manager.session() as session:
        candidates = [c for c in await _candidates(session, user) if c.profile.slug]
    if not candidates:
        return None
    found = await pick(body.question, body.about, candidates, user_id=user.id if user else None,
                       answer_label="What their assistant knows about them and this request")
    if not 1 <= found.index <= len(candidates):
        return None
    chosen = candidates[found.index - 1]
    p = chosen.profile
    first = p.offerings[0] if p.offerings else None
    logger.info("expert matched for the connector", extra={"user_id": str(user.id) if user else None,
                                                           "expert_id": str(chosen.expert.id)})
    return ExpertMatch(expert_id=chosen.expert.id, slug=p.slug or "", name=p.name, first_name=p.first_name,
                       headline=p.headline, reason=found.reason, years_experience=p.years_experience,
                       price=first.price if first else None, duration_minutes=first.duration_minutes if first else None,
                       brief=found.brief)


@router.get(EXPERT_SUGGESTIONS_PATH, response_model=ExpertCards)
async def suggestions(digest: list[str] = Query(default_factory=list), user: User = CurrentUser) -> ExpertCards:  # noqa: B008
    """The member's cards for the answers on screen (`digest`, repeated; owner
    2026-12-20), else their recent ones, newest first; ineligible experts drop out."""
    if not get_settings().app.expert_chats_enabled:
        return ExpertCards(cards=[])
    async with db_manager.session() as session:
        query = select(ExpertSuggestion).where(ExpertSuggestion.user_id == user.id)
        if digest:
            query = query.where(ExpertSuggestion.answer_digest.in_(digest[:MAX_CARDS]))
        rows = list((await session.execute(
            query.order_by(ExpertSuggestion.created_at.desc()).limit(MAX_CARDS)
        )).scalars())
        return ExpertCards(cards=await _cards_for(session, user, rows))
