"""Clarification first, before any score (clarify/in_answer.py): whether to
ask doesn't depend on how important the bare question looks. Missing
details -> the questions, once, with a [Just suggest] button; otherwise what
to assume (and whether it may be an emergency) goes into the details. A
simple fact asks nothing; a plan the user asked for is never held up."""
import logging

from wi_common.pipeline import Step
from wi_super_root.agent.tools.answers import plan
from wi_super_root.agent.tools.answers.clarify import in_answer
from wi_super_root.agent.tools.answers.steps.context import AnswerContext

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")


class Clarify(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        if not in_answer.enabled_for(ctx.from_number):
            return
        ctx.check = check = await in_answer.check(ctx.question, ctx.details, ctx.state, user_id=ctx.user_id)
        if check is None:
            return
        if check.ask and not ctx.make_plan:
            text = check.questions_message()
            logger.info("get_answer", extra={"route": "clarify", "topic": check.topic})
            ctx.reply = (text, {"kind": in_answer.CLARIFY_ARTIFACT_KIND, "text": text, "topic": check.topic,
                                "buttons": [plan.JUST_SUGGEST]})
            return
        ctx.urgent = check.urgent
        if note := check.details_note():
            ctx.details = f"{note} {ctx.details}".strip()
