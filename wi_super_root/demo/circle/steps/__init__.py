"""One file per step (see wi_common.pipeline for the interface each
implements). RECOMMENDATION_PIPELINE is the order they run in.
"""
from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext
from wi_super_root.demo.circle.steps.step01_classify_relevance import ClassifyRelevance
from wi_super_root.demo.circle.steps.step02_resolve_topics import ResolveTopics
from wi_super_root.demo.circle.steps.step03_retrieve_candidates import RetrieveCandidates
from wi_super_root.demo.circle.steps.step04_rerank_candidates import RerankCandidates
from wi_super_root.demo.circle.steps.step04b_suggest_external_fallback import SuggestExternalFallback
from wi_super_root.demo.circle.steps.step04c_generate_synthetic_match import GenerateSyntheticMatch
from wi_super_root.demo.circle.steps.step05_fetch_evidence import FetchEvidence
from wi_super_root.demo.circle.steps.step06_build_context_pack import BuildContextPack
from wi_super_root.demo.circle.steps.step07_write_recommendation import WriteRecommendation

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
