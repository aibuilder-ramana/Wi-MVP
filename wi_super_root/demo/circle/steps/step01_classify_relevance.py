import json
import logging
import uuid

from llm_gateway.usage import Feature, LLMUsage
from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext
from wi_super_root.demo.circle.llm import complete
from wi_super_root.demo.circle.prompts import CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT
from wi_super_root.demo.config import get_settings

logger = logging.getLogger("wi_super_root.circle.classify_relevance")

# Strict Structured Outputs (an enum, not a free-text field the model
# could drift on) instead of loose json_object mode - schema-enforced
# means the API itself guarantees "decision" is exactly "YES" or "NO",
# no defensive .strip().upper() parsing needed to catch a stray variant.
_CLASSIFY_RELEVANCE_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "classify_recommendation_relevance",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "decision": {"type": "string", "enum": ["YES", "NO"]},
                "reason": {"type": "string"},
            },
            "required": ["decision", "reason"],
            "additionalProperties": False,
        },
    },
}


class ClassifyRelevance(Step[ExpertiseContext]):
    """Decides whether this question is even the kind that benefits from
    a people recommendation - most questions aren't, so this cheap check
    runs first and lets everything after it stay short-circuited (see
    ExpertiseContext.addendum / is_done in __init__.py) for the common
    "no" case, without ever touching the database.

    Also the one step in circle/steps/ that substitutes ctx.user_id to a
    shared template account (expertise_template_user_id) when configured -
    every other step always just reads ctx.user_id as whatever it is by
    the time it runs. This whole pipeline is demo-only now (the real
    agent's recommend_people tool was removed rather than pointed at
    synthetic data) - no is_demo_user branch needed here anymore, unlike
    when this lived in wi_people_recommendation and also served real
    accounts. No template configured just means this demo account runs
    against its own (possibly empty) data - ClassifyRelevance/
    RetrieveCandidates handle "nothing there" the same way regardless of
    why it's empty.

    Forces a JSON {decision, reason} reply rather than a bare YES/NO -
    requiring the model to name the specific words behind its decision
    (see the prompt) measurably improved accuracy on real ambiguous
    questions (8/12 -> 11/12 on a test set of real user phrasings) versus
    a bare-word reply, since it can't lean on a vague, unexamined
    justification. The reason itself isn't used downstream - only
    producing it is what improves the decision.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        template_user_id = get_settings().demo.expertise_template_user_id
        if template_user_id:
            ctx.user_id = uuid.UUID(template_user_id)
        if ctx.is_relevant:
            return              # the turn already decided (criticality gate): no second model call
        try:
            result = await complete(
                CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT, ctx.question, 150,
                response_format=_CLASSIFY_RELEVANCE_RESPONSE_FORMAT,
                usage=LLMUsage(Feature.CIRCLE_SEARCH, ctx.user_id),
            )
            ctx.is_relevant = json.loads(result)["decision"] == "YES"
        except Exception:
            logger.warning("relevance check failed; treating the question as not relevant", exc_info=True)
            ctx.is_relevant = False
        if not ctx.is_relevant:
            ctx.addendum = ""
