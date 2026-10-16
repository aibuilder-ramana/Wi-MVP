"""One file per step (see wi_data_access.pipeline for the interface each
implements). PIPELINE is the order they run in - reorder, add, or remove a
step by editing this list; nothing else needs to change.
"""
from wi_data_access.pipeline import Step

from ..context import QueryContext
from .step00_wi_bots_dispatch import WiBotsDispatch
from .step01_classify_intent import ClassifyIntent
from .step02_extract_keywords_and_dates import ExtractKeywordsAndDates
from .step02b_classify_structured_intent import ClassifyStructuredIntent
from .step03_retrieve_by_keyword import RetrieveByKeyword
from .step03b_run_structured_query import RunStructuredQuery
from .step03c_retrieve_by_date_range import RetrieveByDateRange
from .step04_retrieve_fallback_ranked_search import RetrieveFallbackRankedSearch
from .step05_build_context_sections import BuildContextSections
from .step06_synthesize_answer import SynthesizeAnswer
from .step07_general_knowledge_fallback import GeneralKnowledgeFallback
from .step08_not_found_fallback import NotFoundFallback

PIPELINE: list[Step[QueryContext]] = [
    WiBotsDispatch(),
    ClassifyIntent(),
    ExtractKeywordsAndDates(),
    # ClassifyStructuredIntent() / RunStructuredQuery() re-enabled
    # 2026-09-30: real-data test (471 emails, expertise_demo_data) proved
    # category_count_* questions ("how many people emailed about personal
    # finance") fail 0/11 on the free-text path - category is a Topic
    # property, not searchable text, so no keyword/ranked search can find
    # everyone tagged with it. This restores the deterministic path (a
    # real Cypher property filter, computed in code) for exactly that
    # question shape, plus finance/events/cross_type/topics generally.
    ClassifyStructuredIntent(),
    RunStructuredQuery(),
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
    "WiBotsDispatch",
    "ClassifyIntent",
    "ClassifyStructuredIntent",
    "ExtractKeywordsAndDates",
    "GeneralKnowledgeFallback",
    "NotFoundFallback",
    "RetrieveByDateRange",
    "RetrieveByKeyword",
    "RetrieveFallbackRankedSearch",
    "RunStructuredQuery",
    "SynthesizeAnswer",
]
