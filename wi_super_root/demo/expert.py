"""Wi Expert: generate one expert for the user's critical question (demo only).

One model call (structured output) decides whether the message calls for
an expert at all and, if it does, invents one fictional expert for exactly
this need, based where the user lives: who they are, credentials,
certificates, testimonials, price in the local currency, and their first
answer to the question (shown instantly in the chat). It is also the
relevance gate: greetings, small talk and questions about the user's own
data get no expert.

The expert is saved on an ExpertRecommendation row (expert_profile, read
back by wi_common.experts.generated), and the row's token becomes the
card's "Ask {name}" link: the chat with the expert's digital twin, the paid
"schedule a call" step and their profile, on wi-web-service.
"""
import json
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from llm_gateway.clients import LLMClient, acomplete, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import ExpertRecommendation, User
from wi_common.db.session import db_manager
from wi_common.experts import generated, reply
from wi_super_root.demo.config import get_settings
from wi_super_root.demo.result import RecommendationResult

logger = logging.getLogger("wi_super_root.recommendations.expert")

LINK_TTL = timedelta(hours=24)
MAX_OUTPUT_TOKENS = 4000


def _client(usage: LLMUsage) -> LLMClient:
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=usage)


def _str() -> dict[str, str]:
    return {"type": "string"}


def _int() -> dict[str, str]:
    return {"type": "integer"}


def _obj(**props: Any) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _list(item: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": item}


_EXPERT = _obj(
    name=_str(), gender={"type": "string", "enum": ["Woman", "Man"]}, title=_str(), location=_str(),
    years=_int(), rating={"type": "number"}, reviews=_int(), consultations=_int(),
    currency=_str(), price=_int(), price_unit=_str(), bio=_str(),
    credentials=_list(_str()), specialties=_list(_str()), why_trust=_list(_str()),
    certificates=_list(_obj(name=_str(), issuer=_str(), year=_int())),
    linkedin_headline=_str(), linkedin_recommendations=_int(),
    testimonials=_list(_obj(author=_str(), context=_str(), text=_str())),
    languages=_list(_str()), response_time=_str(), repeat_clients=_int(), reason=_str(), question=_str(),
    first_reply=reply.json_schema(),
)

RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "generated_expert",
        "strict": True,
        "schema": _obj(needs_expert={"type": "boolean"}, expert={"anyOf": [_EXPERT, {"type": "null"}]}),
    },
}


_DECIDE = """First decide whether the message is a real need an expert could help with: a problem, decision, plan or goal \
(health, children, money, legal, visas, career, home, travel, relationships, study and so on). Greetings, small \
talk, thanks, vague messages and questions about the user's own emails, calendar, reminders or contacts need no \
expert: {"needs_expert": false, "expert": null}.

Otherwise invent ONE"""
# The turn already decided this question deserves an expert (criticality
# gate): no second judgement here, so the score and the card always agree.
_DECIDED = """This message has already been judged a real need an expert can help with: set "needs_expert" to true.

Invent ONE"""


# Marks what follows the question in the message: context about the user,
# not their words (claude_connector.expert_context).
CONTEXT_MARK = "--- Context (from their assistant and Wi, not the user's words) ---"


def system_prompt(where: str, *, decided: bool = False) -> str:
    return f"""You create the expert a user could pay to talk to about their message, for a product demo.

{_DECIDED if decided else _DECIDE} fictional expert who is the ideal fit for exactly this need:
- The user is based in: {where}. Place the expert there (city, or the nearest big city) with credentials, \
certificates and institutions that make sense in that country. price_unit is "30-min call"; price it in the \
local currency at a realistic rate for a top expert there. "currency" is the symbol (₹, $, £, €), "price" a whole number.
- name: first and last name only, no "Dr." or other title, common in that country, clearly not a famous or real public person.
- title: their role in under 50 characters ("Pediatric sleep and child care specialist").
- years 6-25, rating 4.6-4.9, reviews 60-600, consultations 200-3000, repeat_clients 50-85.
- credentials, specialties, why_trust: 3 short items each (under 70 characters). why_trust items are concrete track \
record ("Has guided 1,200+ families through newborn sleep").
- certificates: 3, each with issuer and year. linkedin_headline: like a real LinkedIn headline. linkedin_recommendations 20-90.
- testimonials: 3 from past clients - first name and last initial, who they were (under 40 characters), and one or \
two sentences that mention a concrete result.
- languages: 2-3 spoken where they are based. response_time like "within 2 hours".
- bio: 1-2 sentences.
- reason: one sentence to the user (under 120 characters) on why this expert fits them: their need and, when the \
context says something about them (work, experience, goals, situation), that too. Never use the \
expert's name or "he"/"she" - start with a verb, like "Has helped 1,200+ Bengaluru parents choose a nanny or daycare".
- question: the user's question written clearly, as they would put it to an expert, in first person: fix typos and \
grammar, combine their messages into one, keep every detail they gave (amounts, places, ages, dates) and add nothing \
they didn't say. E.g. "bangkok, kosamui and phuket" after "can you recommend some hotels" becomes "Can you \
recommend hotels I can book in Bangkok, Ko Samui and Phuket?".
- first_reply: the expert's first reply to that question, as their AI twin, in first person. It must be genuinely \
useful on its own - real, actionable expert advice, not a sales pitch.

{reply.RULES}

Reply with JSON only."""


async def _where(user_id: uuid.UUID) -> str:
    """The user's city and country only (never the area or anything finer)."""
    try:
        async with db_manager.session() as session:
            user = await session.get(User, user_id)
    except Exception:
        logger.warning("expert location lookup failed", exc_info=True)
        return "unknown - pick the country their message suggests, else the United States"
    parts = [p for p in ((user.location_city, user.location_country) if user else ()) if p]
    return ", ".join(parts) if parts else "unknown - pick the country their message suggests, else the United States"


async def generate_expert(
    question: str, *, user_id: uuid.UUID, decided: bool = False, context: str = "",
) -> generated.GeneratedExpert | None:
    """The expert for this question, or None when it needs none or the
    call fails. `decided`: the turn already decided it deserves one."""
    try:
        client = _client(LLMUsage(Feature.EXPERT_MATCH, user_id))
        message = f"{question}\n\n{CONTEXT_MARK}\n{context}" if context.strip() else question
        raw = await acomplete(client, system_prompt(await _where(user_id), decided=decided), message,
                              MAX_OUTPUT_TOKENS, RESPONSE_FORMAT, 0.4)
        data = json.loads(raw)
    except Exception:
        logger.error("expert generation failed", exc_info=True)
        return None
    if not (decided or data.get("needs_expert")) or not isinstance(data.get("expert"), dict):
        return None
    expert = generated.parse(data["expert"])
    if expert is None:
        logger.warning("generated expert failed validation")
    return expert


async def save_recommendation(
    user_id: uuid.UUID, question: str, expert: generated.GeneratedExpert, keep: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The ExpertRecommendation row. Returns the card data the WhatsApp
    side needs: {"token", "expert_id", "reason", "profile"}.

    `keep` (the connector's {"conversation", "about_user"}) is stored with
    the link under expert_profile["context"] - for the expert chat, booking
    and a later sign-in - and only while the link lives: the retention sweep
    removes it once the link expires (agent/memory/chat/retention.py)."""
    profile = expert.model_dump()
    kept = {key: value for key, value in (keep or {}).items() if value.strip()}
    card = {"token": secrets.token_urlsafe(16), "expert_id": generated.slug(expert.name),
            "reason": expert.reason, "profile": profile}
    async with db_manager.session() as session:
        session.add(ExpertRecommendation(
            token=card["token"], user_id=user_id, expert_id=card["expert_id"], question=expert.question or question,
            reason=expert.reason, expert_profile={**profile, "context": kept} if kept else profile,
            expires_at=datetime.now(UTC) + LINK_TTL,
        ))
    return card


async def get_expert_result(
    user_id: uuid.UUID, question: str, *, decided: bool = False, context: str = "",
    keep: dict[str, str] | None = None,
) -> RecommendationResult:
    """`context`: what is known about the user and the conversation (the
    Claude/ChatGPT connector), to pick the expert and say why they fit.
    `keep`: what to store with the link for later (save_recommendation)."""
    expert = await generate_expert(question, user_id=user_id, decided=decided, context=context)
    if expert is None:
        return RecommendationResult()
    card = await save_recommendation(user_id, question, expert, keep)
    logger.info("expert generated", extra={"expert_title": expert.title, "expert_location": expert.location})
    return RecommendationResult(addendum=f"An expert who can help:\n- {expert.name}, {expert.title}: {expert.reason}",
                                kind="expert", candidates=[card])
