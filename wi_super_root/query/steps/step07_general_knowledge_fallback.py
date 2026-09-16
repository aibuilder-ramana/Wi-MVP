from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..helpers import answer_from_general_knowledge


class GeneralKnowledgeFallback(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        if ctx.intent == "GENERAL_QUESTION":
            ctx.answer = await answer_from_general_knowledge(ctx.question)
