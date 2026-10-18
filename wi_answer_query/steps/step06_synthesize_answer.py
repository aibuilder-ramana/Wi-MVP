from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..helpers import synthesize_grounded_answer


class SynthesizeAnswer(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        ctx.answer = await synthesize_grounded_answer(
            ctx.question, ctx.facts, ctx.entities, ctx.messages, ctx.communities,
            comparison_periods=ctx.comparison_periods,
            completeness_caveat=ctx.completeness_caveat,
        )
