from wi_common.pipeline import Step

from ..context import QueryContext
from ..helpers import NOT_FOUND_MESSAGE


class NotFoundFallback(Step[QueryContext]):
    async def run(self, ctx: QueryContext) -> None:
        ctx.answer = NOT_FOUND_MESSAGE
