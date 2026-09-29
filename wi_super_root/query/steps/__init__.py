"""One file per step (see wi_data_access.pipeline for the interface each
implements). PIPELINE is the order they run in - reorder, add, or remove a
step by editing this list; nothing else needs to change.
"""
from wi_data_access.pipeline import Step

from ..context import QueryContext
from .step01_classify_intent import ClassifyIntent
from .step02_extract_keywords_and_dates import ExtractKeywordsAndDates
from .step02b_classify_structured_intent import ClassifyStructuredIntent
from .step03_retrieve_by_keyword import RetrieveByKeyword
from .step03b_run_structured_query import RunStructuredQuery
from .step04_retrieve_fallback_ranked_search import RetrieveFallbackRankedSearch
from .step05_build_context_sections import BuildContextSections
from .step06_synthesize_answer import SynthesizeAnswer
from .step07_general_knowledge_fallback import GeneralKnowledgeFallback
from .step08_not_found_fallback import NotFoundFallback

PIPELINE: list[Step[QueryContext]] = [
    ClassifyIntent(),
    ExtractKeywordsAndDates(),
    # ClassifyStructuredIntent() / RunStructuredQuery() disabled 2026-09-29
    # at the user's request - deferred, not removed. Re-add both lines to
    # restore the deterministic domain-specific answer path (finance,
    # people-counting, events, cross_type, topics). With both out,
    # ctx.structured_result stays unset and every question falls through
    # to the free-text retrieval/synthesis path below unconditionally.
    RetrieveByKeyword(),
    RetrieveFallbackRankedSearch(),
    BuildContextSections(),
    SynthesizeAnswer(),
    GeneralKnowledgeFallback(),
    NotFoundFallback(),  # always last - guarantees ctx.answer is never None
]

__all__ = [
    "PIPELINE",
    "BuildContextSections",
    "ClassifyIntent",
    "ClassifyStructuredIntent",
    "ExtractKeywordsAndDates",
    "GeneralKnowledgeFallback",
    "NotFoundFallback",
    "RetrieveByKeyword",
    "RetrieveFallbackRankedSearch",
    "RunStructuredQuery",
    "SynthesizeAnswer",
]
