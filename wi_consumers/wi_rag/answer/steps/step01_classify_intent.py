from wi_common.pipeline import Step

from ..context import QueryContext
from ..helpers import UNCLEAR_MESSAGE, WRITE_ACTION_MESSAGE, classify_message


class ClassifyIntent(Step[QueryContext]):
    """Runs first in PIPELINE, for every account - this package has no
    demo-specific logic at all. Which account's data to read (a demo
    user's own vs. a shared template) is decided entirely by the caller
    before answer_query is ever invoked - see wi_demo/pipeline.py's
    compute_answer and wi_super_root/whatsapp/turns.py's early
    is_demo_user branch, both of which route around this package
    entirely for demo users... except wi_demo still calls answer_query
    itself for the actual answer, just with whichever user_id it already
    decided to use.
    """

    async def run(self, ctx: QueryContext) -> None:
        if ctx.skip_intent_classification:
            # The caller (the LangGraph agent, via ask_personal_knowledge_base)
            # already decided this needs the personal knowledge base - see
            # QueryContext.skip_intent_classification's own docstring for why
            # re-deciding here would be redundant, not safer.
            ctx.intent = "PERSONAL_QUESTION"
            return
        ctx.intent = await classify_message(ctx.question, user_id=ctx.user_id)
        if ctx.intent == "WRITE_ACTION":
            ctx.answer = WRITE_ACTION_MESSAGE
        elif ctx.intent == "UNCLEAR":
            ctx.answer = UNCLEAR_MESSAGE
