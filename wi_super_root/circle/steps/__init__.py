"""One file per step (see wi_data_access.pipeline for the interface each
implements). RECOMMENDATION_PIPELINE is the order they run in.
"""
from wi_data_access.pipeline import Step

from ..context import ExpertiseContext
from .step01_classify_relevance import ClassifyRelevance
from .step02_resolve_topics import ResolveTopics
from .step03_retrieve_candidates import RetrieveCandidates
from .step04_rerank_candidates import RerankCandidates
from .step04c_generate_synthetic_match import GenerateSyntheticMatch
from .step04b_suggest_external_fallback import SuggestExternalFallback
from .step05_fetch_evidence import FetchEvidence
from .step06_build_context_pack import BuildContextPack
from .step07_write_recommendation import WriteRecommendation

RECOMMENDATION_PIPELINE: list[Step[ExpertiseContext]] = [
    ClassifyRelevance(),
    ResolveTopics(),
    RetrieveCandidates(),
    RerankCandidates(),
    # Tries to fill a zero-finalist gap by growing the (already fully
    # synthetic) network itself before ever falling back to suggesting an
    # outside platform - see step04c's docstring.
    GenerateSyntheticMatch(),
    SuggestExternalFallback(),
    FetchEvidence(),
    BuildContextPack(),
    WriteRecommendation(),
]

__all__ = ["RECOMMENDATION_PIPELINE"]
