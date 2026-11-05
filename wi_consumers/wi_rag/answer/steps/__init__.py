"""One file per step (see wi_common.pipeline for the interface each
implements). PIPELINE is the order they run in - reorder, add, or remove a
step by editing this list; nothing else needs to change.
"""
from wi_common.pipeline import Step

from ..context import QueryContext
from .step01_classify_intent import ClassifyIntent
from .step02_extract_keywords_and_dates import ExtractKeywordsAndDates
from .step02c_check_data_completeness import CheckDataCompleteness
from .step03_retrieve_by_keyword import RetrieveByKeyword
from .step03c_retrieve_by_date_range import RetrieveByDateRange
from .step04_retrieve_fallback_ranked_search import RetrieveFallbackRankedSearch
from .step05_build_context_sections import BuildContextSections
from .step06_synthesize_answer import SynthesizeAnswer
from .step07_general_knowledge_fallback import GeneralKnowledgeFallback
from .step08_not_found_fallback import NotFoundFallback

PIPELINE: list[Step[QueryContext]] = [
    ClassifyIntent(),
    ExtractKeywordsAndDates(),
    # The deterministic structured/-domain layer (ClassifyStructuredIntent/
    # RunStructuredQuery, code-computed counts/sums/comparisons for
    # people/events/finance/topics/etc. ahead of retrieval) was removed
    # entirely (2026-10, explicit request), not just disabled - every
    # question goes through plain fetch + free-text synthesis now. Known,
    # accepted tradeoff: this is the exact path that was previously found
    # (2026-09-30, a 471-email real-data test) to fail 0/11 on
    # category-count questions like "how many people emailed about
    # personal finance" - a category is a Topic property, not searchable
    # text, so no keyword/ranked search finds everyone tagged with it.
    # Re-add it as a new package if that tradeoff turns out to matter -
    # the git history of this file (and wi_consumers/wi_rag/answer/structured/) has
    # the previous working version to start from.
    CheckDataCompleteness(),
    RetrieveByKeyword(),
    RetrieveByDateRange(),
    RetrieveFallbackRankedSearch(),
    BuildContextSections(),
    SynthesizeAnswer(),
    GeneralKnowledgeFallback(),
    NotFoundFallback(),  # always last - guarantees ctx.answer is never None
]

__all__ = [
    "PIPELINE",
    "BuildContextSections",
    "CheckDataCompleteness",
    "ClassifyIntent",
    "ExtractKeywordsAndDates",
    "GeneralKnowledgeFallback",
    "NotFoundFallback",
    "RetrieveByDateRange",
    "RetrieveByKeyword",
    "RetrieveFallbackRankedSearch",
    "SynthesizeAnswer",
]
