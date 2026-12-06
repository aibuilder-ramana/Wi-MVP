"""get_answer: the agent's one tool for a question that needs an answer
from the web. Research and the quick web answer are plain functions behind
it; the agent never chooses between them.

    The steps, one file each, in answers/steps/ (see its __init__ for the
    order and how to add one): already asked this turn? -> clarification
    first -> score the complete question -> the follow-up line -> research
    or the quick answer -> the plan offer.

Only questions reach the service: greetings, reminders, email, calendar
and food never call get_answer.
"""
import logging
import uuid
from typing import Annotated, Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from wi_common.pipeline import run_pipeline
from wi_super_root.agent.clarify import question as clarify_question
from wi_super_root.agent.tools.answers import plan, web_search
from wi_super_root.agent.tools.answers import research as _research
from wi_super_root.agent.tools.answers.criticality import gate as criticality_gate
from wi_super_root.agent.tools.answers.steps import ANSWER_PIPELINE
from wi_super_root.agent.tools.answers.steps import context as steps_context

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")

# Kept here for the callers (graph.py, turns.py, tests).
RESEARCH_ARTIFACT_KIND = steps_context.RESEARCH_ARTIFACT_KIND
ANSWER_ARTIFACT_KIND = steps_context.ANSWER_ARTIFACT_KIND
ALREADY_ASKED = steps_context.ALREADY_ASKED
with_profile = steps_context.with_profile
about_user = steps_context.about_user


@tool(response_format="content_and_artifact")
async def get_answer(
    question: str, details: str, config: RunnableConfig, state: Annotated[dict[str, Any], InjectedState],
    make_plan: bool = False,
) -> tuple[str, dict[str, Any] | None]:
    """Answer any question that needs information or advice from the web:
    facts, news, prices, recommendations, plans, what to do, which to
    choose. Not for the user's own email, calendar, reminders or orders -
    look those up with their own tools first, and pass what you found in
    details if the question also needs the web.

    question: the user's question, complete and standing on its own
    (include what they answered if Wi asked them first; turn a short reply
    like "yes" into the full question).
    details: everything that should shape the answer - what they told you,
    the "details they gave" / "not given" note if there is one, and facts
    from their email, calendar or orders. Never include email addresses,
    phone numbers or full names.

    Wi decides how deep to go. If the reply comes back as a finished answer
    with steps and sources, it goes to the user exactly as returned: add
    nothing after it. It may instead come back as a few questions for the
    user: those are sent as they are - stop there and don't call get_answer
    again until the user replies. When they reply, call get_answer with the
    complete question including their answers (put what they answered in
    details); it will not ask again.
    make_plan: true when the user wants a plan Wi tracks with them ("make it
    a plan", or they tapped Make it a plan) - question is then the goal the
    plan is for, from the conversation.
    """
    return await answer(question, details, config, state, make_plan=make_plan)


async def answer(  # noqa: PLR0913 - the tool's fields plus how it was reached
    question: str, details: str, config: RunnableConfig, state: dict[str, Any], *, make_plan: bool = False,
    answered: bool = False,
) -> tuple[str, dict[str, Any] | None]:
    """get_answer itself, callable from code (agent/reply/: answers to
    clarifying questions and the plan offer): the steps in answers/steps/,
    in order, until one has the reply. answered: the user just answered
    Wi's clarifying questions - they are never asked again."""
    ctx = steps_context.AnswerContext(question, details, config, state, make_plan=make_plan, answered=answered)
    await run_pipeline(ANSWER_PIPELINE, ctx, steps_context.is_done)
    return ctx.reply if ctx.reply is not None else (ctx.text, ctx.artifact)
