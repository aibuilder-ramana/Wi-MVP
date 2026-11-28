"""Wi Expert: recommend experts for the user's question (demo only).

A narrow LLM call (fast model, structured output) decides whether the
message calls for an expert at all, and if so picks up to three from the
mock pool in wi_common.experts, each with a one-line reason. It is also the
relevance gate: greetings, small talk and questions about the user's own
data get no experts.

Each pick is saved as an ExpertRecommendation row, and its token becomes the
"See their answer" link (/expert/{token} on wi-web-service). That page shows
why the expert was picked, their digital twin's answer and the paid "talk to
them" step.
"""
import asyncio
import json
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from llm_gateway.clients import LLMClient, acomplete, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import ExpertRecommendation
from wi_common.db.session import db_manager
from wi_common.experts import EXPERTS, get_expert
from wi_super_root.demo.config import get_settings
from wi_super_root.demo.result import RecommendationResult

logger = logging.getLogger("wi_super_root.recommendations.expert")

MIN_EXPERTS = 2
MAX_EXPERTS = 3
LINK_TTL = timedelta(hours=24)
_MAX_REASON_CHARS = 140


def _fast_client(usage: LLMUsage) -> LLMClient:
    cfg = get_settings().llm
    return build_client(cfg.provider, cfg.fast_model or cfg.model, cfg.api_key, cfg.base_url, usage=usage)


_PICK_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "expert_picks",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "experts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "enum": [e.id for e in EXPERTS]},
                            "reason": {"type": "string"},
                        },
                        "required": ["id", "reason"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["experts"],
            "additionalProperties": False,
        },
    },
}


def _system_prompt() -> str:
    pool = "\n".join(
        f"- {e.id}: {e.name}, {e.title}. Specialties: {', '.join(e.specialties)}. {e.bio}" for e in EXPERTS
    )
    return f"""You recommend experts a user could pay to talk to about their message.

Experts:
{pool}

First decide whether the message is a real need an expert could help with: a problem, decision, plan or goal. Greetings, small talk, thanks, vague messages and questions about the user's own emails, calendar or contacts get no experts: {{"experts": []}}.

Otherwise return {MIN_EXPERTS} or {MAX_EXPERTS} experts, most relevant first: the best fit, then the next closest ones whose expertise is related to the need (for an insurance question, a financial planner is a reasonable second). For each, "reason" is one sentence (under 120 characters) telling the user why this expert fits their question, written to the user ("Has helped 80+ founders raise a seed round like yours"). Don't use the expert's name in the reason.

Reply with JSON only."""


async def pick_experts(question: str, *, user_id: uuid.UUID) -> list[tuple[str, str]]:
    """[(expert_id, reason)], best first. Empty when the message doesn't call
    for an expert, or when the LLM call fails."""
    try:
        client = _fast_client(LLMUsage(Feature.EXPERT_MATCH, user_id))
        raw = await acomplete(client, _system_prompt(), question, 400, _PICK_RESPONSE_FORMAT, 0.0)
        picks = json.loads(raw).get("experts") or []
    except Exception:
        logger.error("expert pick failed", exc_info=True)
        return []

    chosen: list[tuple[str, str]] = []
    for pick in picks:
        expert_id = pick.get("id", "")
        if get_expert(expert_id) is None or any(expert_id == seen for seen, _ in chosen):
            continue
        chosen.append((expert_id, (pick.get("reason") or "").strip()[:_MAX_REASON_CHARS]))
        if len(chosen) >= MAX_EXPERTS:
            break
    return chosen


async def save_recommendations(user_id: uuid.UUID, question: str, picks: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """One ExpertRecommendation row per pick. Returns the card data the
    WhatsApp side needs: [{"token", "expert_id", "reason"}]."""
    expires_at = datetime.now(UTC) + LINK_TTL
    cards = [{"token": secrets.token_urlsafe(16), "expert_id": expert_id, "reason": reason} for expert_id, reason in picks]
    async with db_manager.session() as session:
        for card in cards:
            session.add(ExpertRecommendation(
                token=card["token"], user_id=user_id, expert_id=card["expert_id"],
                question=question, reason=card["reason"], expires_at=expires_at,
            ))
    return cards


async def get_expert_result(user_id: uuid.UUID, question: str) -> RecommendationResult:
    picks = await pick_experts(question, user_id=user_id)
    if not picks:
        return RecommendationResult()
    cards = await save_recommendations(user_id, question, picks)
    lines = [f"- {expert.name}: {c['reason']}" for c in cards if (expert := get_expert(c["expert_id"])) is not None]
    logger.info("experts recommended", extra={"expert_ids": [c["expert_id"] for c in cards]})
    return RecommendationResult(addendum="Experts who can help:\n" + "\n".join(lines), kind="expert", candidates=cards)
