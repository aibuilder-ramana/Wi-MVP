"""get_answer itself: the steps in answers/steps/, in order, until one has
the reply. Called by the get_answer tool (agent/tools/answers/) and from
code (agent/reply/: answers to clarifying questions and the plan offer's
yes) - so the agent's tool stays a thin entry point.
"""
from typing import Any

from langchain_core.runnables import RunnableConfig

from wi_common.pipeline import run_pipeline
from wi_super_root.agent.answers.steps import ANSWER_PIPELINE
from wi_super_root.agent.answers.steps import context as steps_context

# For the callers (graph.py, whatsapp/turns.py, tests).
RESEARCH_ARTIFACT_KIND = steps_context.RESEARCH_ARTIFACT_KIND
ANSWER_ARTIFACT_KIND = steps_context.ANSWER_ARTIFACT_KIND
ALREADY_ASKED = steps_context.ALREADY_ASKED
with_profile = steps_context.with_profile
about_user = steps_context.about_user


async def answer(  # noqa: PLR0913 - the tool's fields plus how it was reached
    question: str, details: str, config: RunnableConfig, state: dict[str, Any], *, make_plan: bool = False,
    answered: bool = False,
) -> tuple[str, dict[str, Any] | None]:
    """answered: the user just answered Wi's clarifying questions - they
    are never asked again."""
    ctx = steps_context.AnswerContext(question, details, config, state, make_plan=make_plan, answered=answered)
    await run_pipeline(ANSWER_PIPELINE, ctx, steps_context.is_done)
    return ctx.reply if ctx.reply is not None else (ctx.text, ctx.artifact)
