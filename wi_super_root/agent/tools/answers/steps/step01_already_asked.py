"""A second get_answer call in the same turn after questions went out: ask
nothing, research nothing - the user hasn't answered yet (live, the same
questions went out twice, 2026-12-04)."""
import logging

from wi_common.pipeline import Step
from wi_super_root.agent.clarify import question as clarify_question
from wi_super_root.agent.tools.answers.steps.context import ALREADY_ASKED, AnswerContext

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")


class AlreadyAsked(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        if clarify_question.asked_this_turn(ctx.state.get("messages") or []):
            logger.info("get_answer", extra={"route": "already_asked"})
            ctx.reply = (ALREADY_ASKED, None)
