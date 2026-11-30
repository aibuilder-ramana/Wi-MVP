"""get_answer: the agent's one tool for a question that needs an answer
from the web. Research and the quick web answer are plain functions behind
it; the agent never chooses between them.

    1. score the question once with wi-criticality (criticality/gate.py),
       the question alone - it already stands on its own
    2. score >= RESEARCH_THRESHOLD -> Exa research (answers/research.py):
       steps, videos, sources, sent to the user exactly as returned; the
       Circle and Wi Expert cards follow the reply (demo numbers)
    3. otherwise (lower, the service failed, or no score because this
       number isn't scored) -> the quick web answer (research/web_search.py),
       which goes back to the agent to reply with

Only questions reach the service: greetings, reminders, email, calendar
and food never call get_answer.
"""
import logging
from typing import Annotated, Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from wi_super_root.agent.memory import context as memory_context
from wi_super_root.agent.tools.answers import research as _research
from wi_super_root.agent.tools.answers import web_search
from wi_super_root.agent.tools.answers.criticality import gate as criticality_gate

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")

RESEARCH_ARTIFACT_KIND = "research"


def with_profile(details: str, profile_text: str | None) -> str:
    known = (profile_text or "").replace("\n", "; ").strip()
    details = details.strip()
    if not known:
        return details
    return f"{details} | about the user: {known}" if details else f"about the user: {known}"


def about_user(state: dict[str, Any], details: str = "") -> str:
    """For the quick answer: time zone, profile, the agent's details and the
    last turns of the conversation (agent/memory/context.py)."""
    parts = []
    if tz_name := state.get("timezone"):
        parts.append(f"time zone {tz_name}")
    if profile := with_profile(details, state.get("profile")):
        parts.append(profile)
    # The user's words only: this model searches the web with them, and Wi's
    # replies can quote email or calendar content.
    recent = memory_context.recent_exchanges(state.get("messages") or [], memory_context.QUICK_ANSWER_TURNS, users_only=True)
    if recent:
        parts.append("their recent messages, oldest first: " + " | ".join(e.text[:300] for e in recent))
    return "; ".join(parts)


@tool(response_format="content_and_artifact")
async def get_answer(
    question: str, details: str, config: RunnableConfig, state: Annotated[dict[str, Any], InjectedState],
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
    nothing after it.
    """
    user_id = config["configurable"]["user_id"]
    verdict = await criticality_gate.classify_turn(question, str(state.get("about_user") or ""))
    deep = criticality_gate.goes_deep(verdict)
    logger.info("get_answer", extra={
        "route": "research" if deep else "quick",
        "score": verdict.score if verdict else None,
        "status": verdict.status if verdict else "not_scored",
    })
    if deep:
        text = await _research.research(question, with_profile(details, state.get("profile")), user_id)
        return text, {"kind": RESEARCH_ARTIFACT_KIND, "text": text}
    text = await web_search.quick_answer(
        question, user_id=user_id, tz_name=state.get("timezone"), about_user=about_user(state, details),
    )
    return text, None
