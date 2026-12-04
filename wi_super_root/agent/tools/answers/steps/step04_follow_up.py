"""The line after the answer: for an emergency, the questions to ask after
it (clarify/in_answer.py); for "Make it a plan", the weekly WhatsApp
check-in on it (answers/plan.py, through wi_nudges)."""
import uuid

from wi_common.pipeline import Step
from wi_super_root.agent.tools.answers import plan
from wi_super_root.agent.tools.answers.steps.context import AnswerContext


class FollowUp(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        if ctx.make_plan:
            key = str(ctx.config["configurable"].get("inbound_message_id") or uuid.uuid4().hex)
            ctx.follow_up = await plan.weekly_check_in(ctx.user_id, ctx.from_number, ctx.question, key)
        elif ctx.check is not None:
            ctx.follow_up = ctx.check.follow_up_text()
