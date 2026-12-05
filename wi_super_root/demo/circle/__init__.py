"""People-recommendation pipeline: "who in my network has dealt with
this before". Runs after the agent's answer for demo-allowlisted phones
(see whatsapp/turns.py, via recommendations/__init__.py); it never shares
steps, prompts, or state with the agent.

Design: github.com/aibuilder-ramana/Wi-Expertise-Gen's
RAG_INGESTION_AND_PEOPLE_RECOMMENDATIONS.md - a hybrid pipeline (LLM for
intent/topic-resolution/explanation only, structured SQL for retrieval
and ranking), not "embed everything and let the LLM search."

Lived in wi_people_recommendation, then wi_demo; moved into
wi_super_root when wi_demo was deleted. Demo-only - the real agent has
no recommend_people tool.

get_recommendation_result returns a RecommendationResult (see
../result.py) - addendum is "" (never None) when nothing's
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

from wi_common.pipeline import run_pipeline
from wi_super_root.demo.circle.context import ExpertiseContext
from wi_super_root.demo.circle.steps import RECOMMENDATION_PIPELINE
from wi_super_root.demo.result import RecommendationResult

__all__ = ["ExpertiseContext", "RECOMMENDATION_PIPELINE", "get_recommendation_result"]

_ADDENDUM_KIND_MAP = {"people": "circle_people", "external_fallback": "circle_external"}


async def get_recommendation_result(user_id: uuid.UUID, question: str, *, decided: bool = False) -> RecommendationResult:
    """`decided`: the turn already decided the question deserves cards, so
    ClassifyRelevance doesn't ask the model again."""
    ctx = ExpertiseContext(user_id=user_id, question=question, is_relevant=True if decided else None)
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
