"""People-recommendation pipeline: "who in my network has dealt with
this before" - a second, fully separate pipeline from
wi_super_root.query's answer pipeline. Runs in parallel with it on every
incoming WhatsApp message (see main.py's _answer_and_reply); the two
never share steps, prompts, or state.

Design: github.com/aibuilder-ramana/Wi-Expertise-Gen's
RAG_INGESTION_AND_PEOPLE_RECOMMENDATIONS.md - a hybrid pipeline (LLM for
intent/topic-resolution/explanation only, structured SQL for retrieval
and ranking), not "embed everything and let the LLM search."

get_recommendation_addendum returns (text, kind) - text is "" (never None)
when nothing's worth recommending, so callers can always safely
concatenate it onto the main answer without a None-check. kind is
"people" when the text names real people from the network, or
"external_fallback" when it's a suggested outside resource instead (see
context.py's addendum_kind) - callers use this to word the two cases
differently (see main.py's _answer_and_reply), since a platform
suggestion isn't "people who might help." kind is "" when text is "".
"""
import uuid
from typing import Tuple

from wi_data_access.pipeline import run_pipeline

from .context import ExpertiseContext
from .steps import RECOMMENDATION_PIPELINE

__all__ = ["ExpertiseContext", "RECOMMENDATION_PIPELINE", "get_recommendation_addendum"]


async def get_recommendation_addendum(user_id: uuid.UUID, question: str) -> Tuple[str, str]:
    ctx = ExpertiseContext(user_id=user_id, question=question)
    await run_pipeline(RECOMMENDATION_PIPELINE, ctx, is_done=lambda c: c.addendum is not None)
    if not ctx.addendum:
        return "", ""
    return ctx.addendum, ctx.addendum_kind or ""
