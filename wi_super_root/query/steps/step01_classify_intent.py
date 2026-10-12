import uuid

from wi_data_access.pipeline import Step
from wi_data_access.utils.demo import is_demo_user

from ...config import get_settings
from ..context import QueryContext
from ..helpers import UNCLEAR_MESSAGE, WRITE_ACTION_MESSAGE, classify_message


class ClassifyIntent(Step[QueryContext]):
    """Runs first in PIPELINE, for every account - every step in this
    pipeline always runs, for demo and real alike, nothing is ever
    skipped or invented. The only thing that differs for a demo account
    is WHICH account's data the rest of the pipeline reads: if a shared
    template account is configured (DemoConfig.expertise_template_user_id),
    _run_demo substitutes ctx.user_id to it before classifying, same as
    the real path otherwise - every later step just reads ctx.user_id as
    whatever it is now and has no idea a substitution happened, or that
    demo accounts exist at all. A demo account with no template
    configured runs exactly like a real account, against its own
    (possibly empty) data - the same NotFoundFallback step that handles
    a real account with no matching data handles this too.
    """

    async def run(self, ctx: QueryContext) -> None:
        if await is_demo_user(ctx.user_id):
            await self._run_demo(ctx)
        else:
            await self._run_real(ctx)

    async def _run_demo(self, ctx: QueryContext) -> None:
        template_user_id = get_settings().demo.expertise_template_user_id
        if template_user_id:
            ctx.user_id = uuid.UUID(template_user_id)
        await self._run_real(ctx)

    async def _run_real(self, ctx: QueryContext) -> None:
        ctx.intent = await classify_message(ctx.question)
        if ctx.intent == "WRITE_ACTION":
            ctx.answer = WRITE_ACTION_MESSAGE
        elif ctx.intent == "UNCLEAR":
            ctx.answer = UNCLEAR_MESSAGE
