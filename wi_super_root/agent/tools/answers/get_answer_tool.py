"""get_answer: the agent's one tool for a question that needs an answer
from the web. Research and the quick web answer are plain functions behind
it; the agent never chooses between them.

    1. score the question once with wi-criticality (criticality/gate.py),
       the question alone - it already stands on its own
    1b. score >= CLARIFY_THRESHOLD (and CLARIFY_IN_ANSWER on for this
       number) -> agent/tools/answers/clarify/in_answer.py: if details that change the answer
       are missing, the questions go to the user exactly as returned, once
       ("anything you skip, I'll assume"); otherwise what to assume, and
       whether it may be an emergency, go into the answer's details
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
from wi_super_root.agent.tools.answers.clarify import in_answer
from wi_super_root.agent.tools.answers.criticality import gate as criticality_gate
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")

RESEARCH_ARTIFACT_KIND = "research"
ALREADY_ASKED = ("These questions were already sent to the user. Stop here and wait for their reply - "
                 "don't call get_answer again in this turn.")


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
    nothing after it. It may instead come back as a few questions for the
    user: those are sent as they are - stop there and don't call get_answer
    again until the user replies. When they reply, call get_answer with the
    complete question including their answers (put what they answered in
    details); it will not ask again.
    """
    return await answer(question, details, config, state)


async def answer(
    question: str, details: str, config: RunnableConfig, state: dict[str, Any],
) -> tuple[str, dict[str, Any] | None]:
    """get_answer itself, callable from code (reply_to_user sends a too-long
    reply here instead)."""
    user_id = config["configurable"]["user_id"]
    # A second call in the same turn after questions went out: ask nothing,
    # research nothing - the user hasn't answered yet.
    if in_answer.asked_this_turn(state.get("messages") or []):
        logger.info("get_answer", extra={"route": "already_asked"})
        return ALREADY_ASKED, None
    verdict = await criticality_gate.classify_turn(question, str(state.get("about_user") or ""))
    deep = criticality_gate.goes_deep(verdict)

    check = await _clarify(question, details, state, config, verdict)
    if check is not None and check.ask:
        text = check.questions_message()
        logger.info("get_answer", extra={"route": "clarify", "score": verdict.score if verdict else None})
        return text, {"kind": in_answer.CLARIFY_ARTIFACT_KIND, "text": text, "topic": check.topic}
    if check is not None and (note := check.details_note()):
        details = f"{note} {details}".strip()

    logger.info("get_answer", extra={
        "route": "research" if deep else "quick",
        "score": verdict.score if verdict else None,
        "status": verdict.status if verdict else "not_scored",
    })
    follow_up = check.follow_up_text() if check is not None else ""
    if deep:
        text = await _research.research(question, with_profile(details, state.get("profile")), user_id)
        if follow_up:
            text = f"{text}\n\n{follow_up}"
        return text, {"kind": RESEARCH_ARTIFACT_KIND, "text": text, "question": question}
    text = await web_search.quick_answer(
        question, user_id=user_id, tz_name=state.get("timezone"), about_user=about_user(state, details),
    )
    return (f"{text}\n\n{follow_up}" if follow_up else text), None


async def _clarify(
    question: str, details: str, state: dict[str, Any], config: RunnableConfig, verdict: Any,
) -> in_answer.Check | None:
    """The questions to ask first, or what to assume - only for a question
    scored at or above CLARIFY_THRESHOLD, on numbers where it is on."""
    from_number = str(config["configurable"].get("from_number") or "")
    score = getattr(verdict, "score", None)
    if score is None or score < get_settings().agent.clarify_threshold or not in_answer.enabled_for(from_number):
        return None
    return await in_answer.check(question, details, state, user_id=config["configurable"]["user_id"])
