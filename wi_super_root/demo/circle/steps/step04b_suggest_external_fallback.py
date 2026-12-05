import logging

from llm_gateway.usage import Feature, LLMUsage
from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext
from wi_super_root.demo.circle.llm import complete
from wi_super_root.demo.circle.prompts import SUGGEST_EXTERNAL_FALLBACK_SYSTEM_PROMPT

logger = logging.getLogger("wi_super_root.circle.external_fallback")


class SuggestExternalFallback(Step[ExpertiseContext]):
    """Runs only when the question genuinely warranted a people
    recommendation (ClassifyRelevance said YES, a topic resolved) but
    nobody in the user's own network matched (RerankCandidates found zero
    finalists) - suggests a real external resource instead of silently
    adding nothing, since "nobody I know can help with this" is a less
    useful answer than "here's how to find someone" for a genuine
    real-world need.

    Never runs for the far more common case of a question that wasn't
    recommendation-relevant at all, or that had real finalists - those
    already set ctx.addendum in an earlier step, and the pipeline's own
    is_done check (see __init__.py's get_recommendation_addendum) means
    this step is simply never reached for them.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        if ctx.finalists:
            return
        try:
            result = await complete(SUGGEST_EXTERNAL_FALLBACK_SYSTEM_PROMPT, ctx.question, 80, usage=LLMUsage(Feature.CIRCLE_SEARCH, ctx.user_id))
            ctx.addendum = result.strip()
            ctx.addendum_kind = "external_fallback"
        except Exception:
            logger.warning("external fallback suggestion failed; none added", exc_info=True)
            ctx.addendum = ""
