"""The answer itself: Exa research (answers/write/research.py, sent to the user
exactly as written) when step03 said so, otherwise the quick web answer
(answers/write/web_search.py, back to the agent to reply with)."""
from wi_common.pipeline import Step
from wi_super_root.agent.answers.steps.context import (
    ANSWER_ARTIFACT_KIND,
    RESEARCH_ARTIFACT_KIND,
    AnswerContext,
    about_user,
    with_profile,
)
from wi_super_root.agent.answers.write import research as _research
from wi_super_root.agent.answers.write import web_search


class WriteAnswer(Step[AnswerContext]):
    async def run(self, ctx: AnswerContext) -> None:
        if ctx.deep:
            text = await _research.research(ctx.question, with_profile(ctx.details, ctx.state.get("profile")), ctx.user_id)
            ctx.artifact = {"kind": RESEARCH_ARTIFACT_KIND, "question": ctx.question}
        else:
            text = await web_search.quick_answer(
                ctx.question, user_id=ctx.user_id, tz_name=ctx.state.get("timezone"),
                about_user=about_user(ctx.state, ctx.details),
            )
        ctx.text = f"{text}\n\n{ctx.follow_up}" if ctx.follow_up else text
        # What Wi knew and assumed, shown above the answer (owner, 2026-12-30), built by
        # code from the clarify check. Then the answer is sent exactly as written, so
        # the block can't be dropped when the agent relays it.
        if ctx.check is not None and (shown := ctx.check.shown_block()):
            ctx.text = f"{shown}\n\n{ctx.text}"
            if ctx.artifact is None:
                ctx.artifact = {"kind": ANSWER_ARTIFACT_KIND, "question": ctx.question}
        if ctx.artifact is not None:
            ctx.artifact["text"] = ctx.text
