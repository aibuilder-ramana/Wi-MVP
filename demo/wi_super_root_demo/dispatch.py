"""Single entry points wi_super_root/answer_pipeline.py calls into once
it already knows an account is demo - every demo-specific decision (which
of the three recommendation_mode behaviors applies, whether an improvised
mock answer exists) lives here, not interleaved into the same functions
that handle a real account. answer_pipeline.py's own functions check
is_demo_user exactly once each and either call here or run the real
pipeline - never both in the same branch.

recommendation_addendum imports wi_super_root.expertise.get_recommendation_
addendum directly (the REAL pipeline) because two of the three demo modes
("persisted" and the expertise_template_user_id path) genuinely need it -
a demo account's "who to ask" deliberately reads the real classify/
resolve/retrieve/rerank pipeline against a template account's real data,
never a separate demo-only reimplementation of that logic. This is the one
place demo code calls back into wi_super_root on purpose, not an
accidental coupling.
"""
import uuid
from typing import List, Optional, Tuple

from wi_super_root.expertise import get_recommendation_addendum

from .config import DemoConfig
from .expertise.demo_mock import get_mock_answer, get_mock_recommendation_addendum


async def recommendation_addendum(
    user_id: uuid.UUID, body: str, demo_config: DemoConfig,
) -> Tuple[str, str, List[str], list]:
    """The full three-way demo recommendation-mode decision, moved out of
    answer_pipeline.py's _safe_recommendation_addendum unchanged - see
    that function's own docstring for what each mode means and why
    expertise_template_user_id is checked first, independent of
    recommendation_mode.
    """
    if demo_config.expertise_template_user_id:
        return await get_recommendation_addendum(
            uuid.UUID(demo_config.expertise_template_user_id), body,
        )
    if demo_config.recommendation_mode == "improvised" and demo_config.roster_user_id:
        # Single LLM call, no structured kind tag (see
        # DEMO_MOCK_RECOMMENDATION_SYSTEM_PROMPT rules 3 vs 4) - defaults
        # to "people" since that's the common case for this roster-mode
        # path, unused while expertise_template_user_id is set (today's
        # production config).
        text = await get_mock_recommendation_addendum(
            body, uuid.UUID(demo_config.roster_user_id), demo_config.cache_similarity_threshold,
        )
        return text, ("people" if text else ""), [], []
    if demo_config.recommendation_mode == "persisted":
        return await get_recommendation_addendum(user_id, body)
    return "", "", [], []


async def improvised_answer(body: str, demo_config: DemoConfig) -> Optional[str]:
    """None means "improvised mode isn't configured for this account" -
    answer_pipeline.py's _answer_or_mock falls through to the real
    answer_query for that case, exactly as before this was extracted (a
    demo account isn't guaranteed an improvised mock just by being demo;
    recommendation_mode has to be "improvised" too). A real, non-None
    return here is the mock's own answer, which may itself be the
    "nothing invented" sentinel - the caller (not this function) decides
    how to word that as DEMO_NOT_FOUND_MESSAGE.
    """
    if demo_config.recommendation_mode != "improvised":
        return None
    return await get_mock_answer(body, demo_config.cache_similarity_threshold)
