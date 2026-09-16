from wi_data_access.pipeline import Step

from ..context import QueryContext
from ..helpers import UNCLEAR_MESSAGE, WRITE_ACTION_MESSAGE, classify_message


class ClassifyIntent(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        ctx.intent = await classify_message(ctx.question)
        if ctx.intent == "WRITE_ACTION":
            ctx.answer = WRITE_ACTION_MESSAGE
        elif ctx.intent == "UNCLEAR":
            ctx.answer = UNCLEAR_MESSAGE
