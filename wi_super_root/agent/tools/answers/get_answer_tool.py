"""get_answer: the agent's one tool for a question that needs an answer
from the web - only the tool the model calls. Everything behind it is in
agent/answers/ (run.py runs its steps: clarify first, score, research or
the quick answer, the plan offer).

Only questions reach it: greetings, reminders, email, calendar and food
never call get_answer.
"""
from typing import Annotated, Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from wi_super_root.agent.answers import run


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
    return await run.answer(question, details, config, state, make_plan=make_plan)

