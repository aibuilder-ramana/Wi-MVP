import logging

from sqlalchemy import select

from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import ExpertiseTopic
from wi_common.db.session import db_manager
from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext
from wi_super_root.demo.circle.llm import complete
from wi_super_root.demo.circle.prompts import TOPIC_RESOLUTION_SYSTEM_PROMPT

logger = logging.getLogger("wi_super_root.circle.resolve_topics")


class ResolveTopics(Step[ExpertiseContext]):
    """Matches the question against this user's topic catalog. No
    embeddings/pgvector yet (see the design doc's tier 3) - this uses the
    LLM directly against the full catalog instead, since it's small
    (dozens of topics, not thousands) and this is exactly the "ambiguous
    topic resolution" use the doc allows the LLM for - lexical/alias
    matching alone would miss a real match like "babysitting" -> Childcare.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        async with db_manager.session() as session:
            result = await session.execute(
                select(ExpertiseTopic).where(ExpertiseTopic.user_id == ctx.user_id)
            )
            topics = list(result.scalars().all())

        # No hard "nothing matched -> addendum=''" short-circuit here
        # (an empty catalog, NONE, or an unparseable reply all just leave
        # ctx.resolved_topics = []) - ClassifyRelevance already confirmed
        # this question genuinely warrants a people recommendation, so
        # step04b_suggest_external_fallback.py, not this step, is what
        # decides what "found nobody" actually means (silence vs. an
        # outside-resource suggestion).
        if not topics:
            return

        catalog = "\n".join(
            f"{t.id} | {t.label} | {', '.join(t.aliases or [])}" for t in topics
        )
        try:
            result_text = await complete(
                TOPIC_RESOLUTION_SYSTEM_PROMPT, f"Topic catalog:\n{catalog}\n\nQuestion: {ctx.question}", 300,
                usage=LLMUsage(Feature.CIRCLE_SEARCH, ctx.user_id),
            )
        except Exception:
            logger.warning("topic resolution failed; no topics this time", exc_info=True)
            return

        result_text = result_text.strip()
        if not result_text or result_text.upper() == "NONE":
            return

        valid_ids = {t.id for t in topics}
        resolved = []
        for pair in result_text.split(","):
            pair = pair.strip()
            if "=" not in pair:
                continue
            topic_id, _, weight_str = pair.partition("=")
            topic_id = topic_id.strip()
            if topic_id not in valid_ids:
                continue
            try:
                weight = float(weight_str.strip())
            except ValueError:
                continue
            resolved.append({"topic_id": topic_id, "weight": max(0.0, min(1.0, weight))})

        ctx.resolved_topics = resolved
