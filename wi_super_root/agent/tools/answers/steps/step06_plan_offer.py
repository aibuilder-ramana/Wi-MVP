"""After an answer to a goal or a bigger request, whatever the score: "Want
to turn this into a plan Wi tracks with you?" [Make it a plan] [No thanks],
as its own message (answers/plan.py). Then the reply is done."""
from wi_common.pipeline import Step
from wi_super_root.agent.tools.answers import plan
from wi_super_root.agent.tools.answers.steps.context import ANSWER_ARTIFACT_KIND, AnswerContext


class PlanOffer(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        offer = plan.offer(ctx.check.complexity if ctx.check else None, ctx.urgent, ctx.make_plan)
        artifact = ctx.artifact
        if offer and artifact is None:
            # A quick answer goes out as it is when the offer follows it (the agent can't add buttons).
            artifact = {"kind": ANSWER_ARTIFACT_KIND, "text": ctx.text, "question": ctx.question}
        if offer and artifact is not None:
            artifact["follow_up"] = offer
        ctx.reply = (ctx.text, artifact)
