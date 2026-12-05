"""After an answer to a goal or a bigger request, whatever the score: "Want
to turn this into a plan Wi tracks with you?" [Make it a plan] [No thanks],
as its own message (answers/plan.py). Then the reply is done."""
from wi_common.pipeline import Step
from wi_super_root.agent.tools.answers import plan
from wi_super_root.agent.tools.answers.steps.context import ANSWER_ARTIFACT_KIND, AnswerContext
from wi_super_root.agent.tools.approvals import open_items
from wi_super_root.agent.tools.approvals.pending import MAKE_PLAN_ANSWER, PLAN_OFFER_KIND
from wi_super_root.config import get_settings


class PlanOffer(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        offer = plan.offer(ctx.check.complexity if ctx.check else None, ctx.urgent, ctx.make_plan)
        if offer and get_settings().agent.open_items_enabled:
            # An open item, so its buttons go exactly to it (open_items.py).
            ref = await open_items.open_item(ctx.user_id, PLAN_OFFER_KIND, {"question": ctx.question})
            offer = {"text": offer["text"], "buttons": [open_items.button(ref, MAKE_PLAN_ANSWER, "Make it a plan"),
                                                        open_items.button(ref, "n", "No thanks")]}
        artifact = ctx.artifact
        if offer and artifact is None:
            # A quick answer goes out as it is when the offer follows it (the agent can't add buttons).
            artifact = {"kind": ANSWER_ARTIFACT_KIND, "text": ctx.text, "question": ctx.question}
        if offer and artifact is not None:
            artifact["follow_up"] = offer
        ctx.reply = (ctx.text, artifact)
