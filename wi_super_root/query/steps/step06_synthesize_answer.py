from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..helpers import synthesize_grounded_answer, synthesize_structured_answer


class SynthesizeAnswer(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        if ctx.structured_result is not None:
            ctx.answer = await synthesize_structured_answer(ctx.question, ctx.structured_result)
            return
        ctx.answer = await synthesize_grounded_answer(
            ctx.question, ctx.facts, ctx.entities, ctx.messages, ctx.communities,
            comparison_periods=ctx.comparison_periods,
        )
