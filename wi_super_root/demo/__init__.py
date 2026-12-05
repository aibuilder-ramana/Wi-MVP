"""Demo only. People recommendations tacked onto the agent's answer for demo-allowlisted
phones (see whatsapp/turns.py): Circle (circle/ - people in the user's
network with relevant expertise) and Wi Expert (expert.py - experts the
user can pay to talk to, with a digital twin preview of their answer).

Both sources return the same fixed RecommendationResult shape (result.py),
so their internals can change without touching the caller. Each is wrapped
so a failure in either can never break the main answer.
"""
import asyncio
import logging
import uuid
from typing import List

from wi_common.config import get_settings as get_data_access_settings
from wi_super_root.demo.circle import get_recommendation_result
from wi_super_root.demo.expert import get_expert_result
from wi_super_root.demo.result import RecommendationResult

logger = logging.getLogger("wi_super_root.recommendations")

__all__ = ["RecommendationResult", "compute_recommendation"]


async def compute_recommendation(
    user_id: uuid.UUID, body: str, users_words: str | None = None, *, decided: bool = False,
) -> list[RecommendationResult]:
    """Circle + Wi Expert gathered together. Returns 0-2 results (one per
    source that produced something), kept separate so a carousel-aware
    caller can build one carousel per source. `users_words`: the whole
    question as the user typed it on WhatsApp (their message and their
    answers to Wi's clarifying questions), for the expert and the chat that
    shows it. `decided`: the turn already decided the question deserves
    cards (criticality gate) - neither source checks relevance again; else
    each self-gates on relevance."""
    circle_result, expert_result = await asyncio.gather(
        _safe_circle_result(user_id, body, decided),
        _safe_expert_result(user_id, users_words or body, decided),
    )
    return [r for r in (circle_result, expert_result) if r.addendum]


async def _safe_circle_result(user_id: uuid.UUID, body: str, decided: bool = False) -> RecommendationResult:
    try:
        if not get_data_access_settings().feature_flags.circle_recommendations_enabled:
            return RecommendationResult()
        return await get_recommendation_result(user_id, body, decided=decided)
    except Exception:
        logger.error("circle recommendation failed", exc_info=True)
        return RecommendationResult()


async def _safe_expert_result(user_id: uuid.UUID, body: str, decided: bool = False) -> RecommendationResult:
    try:
        if not get_data_access_settings().feature_flags.expert_recommendations_enabled:
            return RecommendationResult()
        return await get_expert_result(user_id, body, decided=decided)
    except Exception:
        logger.error("expert recommendation failed", exc_info=True)
        return RecommendationResult()
