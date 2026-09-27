from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..helpers import classify_structured_intent


class ClassifyStructuredIntent(Step[QueryContext]):
    """Flags whether this question needs a code-computed count/sum/
    comparison/existence/enumeration instead of free-text synthesis - see
    ../structured/ for why. Runs after keyword/date extraction so
    RunStructuredQuery can reuse ctx.keywords/ctx.since/ctx.until rather
    than re-extracting them.
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.intent != "PERSONAL_QUESTION":
            return
        ctx.structured_plan = await classify_structured_intent(ctx.user_id, ctx.question)
