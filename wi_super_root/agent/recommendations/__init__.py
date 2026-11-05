"""People recommendations tacked onto the agent's answer for demo-allowlisted
phones (see agent/pipeline.py): Circle (circle/ - people in the user's
network with relevant expertise) and Social (social.py). Moved in from the
deleted wi_demo package, which wi_super_root was the only user of.

Both sources return the same fixed RecommendationResult shape (result.py),
so their internals can change without touching the caller. Each is wrapped
so a failure in either can never break the main answer.
"""
import asyncio
import logging
import uuid
from typing import List

from wi_common.config import get_settings as get_data_access_settings

from .circle import get_recommendation_result
from .result import RecommendationResult
from .social import get_social_result

logger = logging.getLogger("wi_super_root.recommendations")

__all__ = ["RecommendationResult", "compute_recommendation"]


async def compute_recommendation(user_id: uuid.UUID, body: str) -> List[RecommendationResult]:
    """Circle + Social gathered together. Returns 0-2 results (one per
    source that produced something), kept separate rather than merged so a
    carousel-aware caller can build one carousel per source. Both
    self-gate on relevance internally."""
    circle_result, social_result = await asyncio.gather(
        _safe_circle_result(user_id, body),
        _safe_social_result(body),
    )
    return [r for r in (circle_result, social_result) if r.addendum]


async def _safe_circle_result(user_id: uuid.UUID, body: str) -> RecommendationResult:
    try:
        if not get_data_access_settings().feature_flags.circle_recommendations_enabled:
            return RecommendationResult()
        return await get_recommendation_result(user_id, body)
    except Exception:
        logger.error("circle recommendation failed", exc_info=True)
        return RecommendationResult()


async def _safe_social_result(body: str) -> RecommendationResult:
    try:
        if not get_data_access_settings().feature_flags.social_recommendations_enabled:
            return RecommendationResult()
        return await get_social_result(body)
    except Exception:
        logger.error("social recommendation failed", exc_info=True)
        return RecommendationResult()
