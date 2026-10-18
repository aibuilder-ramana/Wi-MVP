"""People-recommendation pipeline: "who in my network has dealt with
this before" - a second, fully separate pipeline from wi_demo.answer's
RAG pipeline. Runs alongside it for every demo WhatsApp message (see
wi_demo/pipeline.py); the two never share steps, prompts, or state.

Design: github.com/aibuilder-ramana/Wi-Expertise-Gen's
RAG_INGESTION_AND_PEOPLE_RECOMMENDATIONS.md - a hybrid pipeline (LLM for
intent/topic-resolution/explanation only, structured SQL for retrieval
and ranking), not "embed everything and let the LLM search."

Moved here from wi_people_recommendation/circle (2026-10, that package
was deleted) - demo-only now; the real agent's recommend_people tool
was removed rather than pointed at this synthetic data.

get_recommendation_result returns a RecommendationResult (see
../recommendation.py) - addendum is "" (never None) when nothing's
worth recommending, so callers can always safely concatenate it onto
the main answer without a None-check. The richer per-finalist detail
(kind/names/raw finalist dicts) this used to also return was only ever
consumed by a WhatsApp carousel-card path that no longer exists (plain
text only, since the agent took over) - dropped from the public return
value accordingly; still available on ctx internally for a future
caller that needs it.
"""
import uuid

from wi_data_access.pipeline import run_pipeline

from ..recommendation import RecommendationResult
from .context import ExpertiseContext
from .steps import RECOMMENDATION_PIPELINE

__all__ = ["ExpertiseContext", "RECOMMENDATION_PIPELINE", "get_recommendation_result"]


async def get_recommendation_result(user_id: uuid.UUID, question: str) -> RecommendationResult:
    ctx = ExpertiseContext(user_id=user_id, question=question)
    await run_pipeline(RECOMMENDATION_PIPELINE, ctx, is_done=lambda c: c.addendum is not None)
    return RecommendationResult(addendum=ctx.addendum or "")
