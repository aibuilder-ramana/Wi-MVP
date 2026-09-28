import json

from wi_data_access.pipeline import Step

from ..context import ExpertiseContext
from ..llm import complete
from ..prompts import CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT


class ClassifyRelevance(Step[ExpertiseContext]):
    """Decides whether this question is even the kind that benefits from
    a people recommendation - most questions aren't, so this cheap check
    runs first and lets everything after it stay short-circuited (see
    ExpertiseContext.addendum / is_done in __init__.py) for the common
    "no" case, without ever touching the database.

    Forces a JSON {decision, reason} reply rather than a bare YES/NO -
    requiring the model to name the specific words behind its decision
    (see the prompt) measurably improved accuracy on real ambiguous
    questions (8/12 -> 11/12 on a test set of real user phrasings) versus
    a bare-word reply, since it can't lean on a vague, unexamined
    justification. The reason itself isn't used downstream - only
    producing it is what improves the decision.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        try:
            result = await complete(
                CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT, ctx.question, 150,
                response_format={"type": "json_object"},
            )
            decision = json.loads(result).get("decision", "")
            ctx.is_relevant = decision.strip().upper() == "YES"
        except Exception:
            ctx.is_relevant = False
        if not ctx.is_relevant:
            ctx.addendum = ""
