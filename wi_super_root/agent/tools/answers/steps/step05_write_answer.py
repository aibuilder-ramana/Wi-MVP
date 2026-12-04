"""The answer itself: Exa research (answers/research.py, sent to the user
exactly as written) when step03 said so, otherwise the quick web answer
(answers/web_search.py, back to the agent to reply with)."""
from wi_common.pipeline import Step
from wi_super_root.agent.tools.answers import research as _research
from wi_super_root.agent.tools.answers import web_search
from wi_super_root.agent.tools.answers.steps.context import (
    RESEARCH_ARTIFACT_KIND,
    AnswerContext,
    about_user,
    with_profile,
)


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
        if ctx.artifact is not None:
            ctx.artifact["text"] = ctx.text
