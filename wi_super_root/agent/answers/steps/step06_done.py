"""The answer is the reply. No plan offer after it (owner, 2026-12-15: no
[Make it a plan] button); asking for a plan in words still makes one
(get_answer(make_plan=True))."""
from wi_common.pipeline import Step
from wi_super_root.agent.answers.steps.context import AnswerContext


class Done(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        ctx.reply = (ctx.text, ctx.artifact)
