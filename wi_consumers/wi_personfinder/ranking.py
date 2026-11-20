"""One bounded LLM call to rank/explain already-retrieved real candidates."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any, TypedDict

from llm_gateway.clients import LLMClient, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings

from .prompts import RANK_PEOPLE_SYSTEM_PROMPT
from .signals import CandidateSignals, request_keywords

logger = logging.getLogger("wi_personfinder.ranking")


class RankedMatch(TypedDict):
    """One ranked candidate: which one, and up to 3 reasons why."""

    candidate_id: str
    reasons: list[str]

_RANK_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "personfinder_ranking",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "matches": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "candidate_id": {"type": "string"},
                            "reasons": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["candidate_id", "reasons"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["matches"],
            "additionalProperties": False,
        },
    },
}


def _client(user_id: uuid.UUID) -> LLMClient:
    cfg = get_settings().llm
    return build_client(
        cfg.provider, cfg.model, cfg.api_key, cfg.base_url, usage=LLMUsage(Feature.PERSONFINDER_RANK, user_id),
    )


def _candidate_payload(candidate: CandidateSignals) -> dict[str, Any]:
    return {
        "candidate_id": candidate.candidate_id,
        "display_name": candidate.display_name,
        "email_domain": candidate.email.rpartition("@")[2],
        "interaction_count": candidate.interaction_count,
        "last_interaction": candidate.last_interaction.isoformat()
        if candidate.last_interaction
        else None,
        "frequency": candidate.frequency,
        "signal_score": candidate.signal_score,
        "evidence": [
            {
                "source_type": item.source_type,
                "reference_id": item.reference_id,
                "observed_at": item.observed_at.isoformat()
                if item.observed_at
                else None,
                "summary": item.summary,
            }
            for item in candidate.evidence
        ],
    }


def _fallback_rank(
    candidates: list[CandidateSignals],
    request: str,
    conversation_context: dict[str, Any] | None,
    max_results: int,
) -> list[RankedMatch]:
    """Conservative fallback for provider failure or malformed output."""
    has_keywords = bool(request_keywords(request, conversation_context))
    eligible = [
        candidate for candidate in candidates if candidate.topical_hit_count > 0
    ]
    if not has_keywords:
        eligible = candidates
    matches: list[RankedMatch] = []
    for candidate in eligible[:max_results]:
        reasons = []
        if candidate.topical_hit_count:
            reasons.append(
                "Their recent interactions include the topic you asked about"
            )
        reasons.append(
            f"You have {candidate.interaction_count} recorded interaction"
            f"{'s' if candidate.interaction_count != 1 else ''} with them"
        )
        matches.append({"candidate_id": candidate.candidate_id, "reasons": reasons[:2]})
    return matches


async def rank_candidates(  # noqa: PLR0913 - user_id and client are keyword-only, passed by name
    candidates: list[CandidateSignals],
    request: str,
    conversation_context: dict[str, Any] | None,
    max_results: int,
    *,
    user_id: uuid.UUID,
    client: LLMClient | None = None,
) -> list[RankedMatch]:
    if not candidates:
        return []

    prompt = json.dumps(
        {
            "request": request,
            "conversation_context": conversation_context or {},
            "max_results": max_results,
            "candidates": [_candidate_payload(candidate) for candidate in candidates],
        },
        default=str,
    )
    try:
        llm = client or _client(user_id)
        raw = await asyncio.to_thread(
            llm.complete,
            RANK_PEOPLE_SYSTEM_PROMPT,
            prompt,
            700,
            _RANK_RESPONSE_FORMAT,
            0.0,
        )
        parsed = json.loads(raw)
        by_id = {candidate.candidate_id: candidate for candidate in candidates}
        seen: set[str] = set()
        ranked: list[RankedMatch] = []
        for item in parsed.get("matches", []):
            candidate_id = str(item.get("candidate_id") or "")
            if candidate_id not in by_id or candidate_id in seen:
                continue
            reasons = [
                str(reason).strip()
                for reason in item.get("reasons", [])
                if str(reason).strip()
            ][:3]
            if not reasons:
                continue
            seen.add(candidate_id)
            ranked.append({"candidate_id": candidate_id, "reasons": reasons})
            if len(ranked) >= max_results:
                break
        return ranked
    except Exception:
        logger.warning(
            "PersonFinder ranking call failed; using deterministic fallback",
            exc_info=True,
        )
        return _fallback_rank(candidates, request, conversation_context, max_results)
