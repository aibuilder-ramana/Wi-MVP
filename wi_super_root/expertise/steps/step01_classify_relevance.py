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
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        try:
            result = await complete(CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT, ctx.question, 5)
            ctx.is_relevant = result.strip().upper().startswith("YES")
        except Exception:
            ctx.is_relevant = False
        if not ctx.is_relevant:
            ctx.addendum = ""
