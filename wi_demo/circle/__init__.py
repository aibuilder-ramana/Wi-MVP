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
the main answer without a None-check. kind/finalists carry the raw
per-finalist data (2026-10, revived) a carousel-aware caller (wi_super_
root/agent/meta_webhook.py) needs to build a WhatsApp carousel instead
of plain text - ctx.addendum_kind "people" maps to kind="circle_people"
(finalists populated), "external_fallback" maps to kind="circle_external"
(finalists stays empty - there's no per-person card to build for a
platform suggestion).
"""
import uuid

from wi_data_access.pipeline import run_pipeline

from ..recommendation import RecommendationResult
from .context import ExpertiseContext
from .steps import RECOMMENDATION_PIPELINE

__all__ = ["ExpertiseContext", "RECOMMENDATION_PIPELINE", "get_recommendation_result"]

_ADDENDUM_KIND_MAP = {"people": "circle_people", "external_fallback": "circle_external"}


async def get_recommendation_result(user_id: uuid.UUID, question: str) -> RecommendationResult:
    ctx = ExpertiseContext(user_id=user_id, question=question)
    await run_pipeline(RECOMMENDATION_PIPELINE, ctx, is_done=lambda c: c.addendum is not None)
    if not ctx.addendum:
        return RecommendationResult()
    kind = _ADDENDUM_KIND_MAP.get(ctx.addendum_kind or "", "")
    finalists = []
    if kind == "circle_people":
        # Attach each finalist's own grounded reason (same text the
        # prose addendum is built from, see step07_write_recommendation.py)
        # so a carousel card can use it directly instead of re-parsing
        # ctx.addendum's prose.
        for finalist in ctx.finalists:
            finalist["reason"] = ctx.card_blurbs.get(finalist["person"].name, "")
        finalists = ctx.finalists
    return RecommendationResult(addendum=ctx.addendum, kind=kind, finalists=finalists)
