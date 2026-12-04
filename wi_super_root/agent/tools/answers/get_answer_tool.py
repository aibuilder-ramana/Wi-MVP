"""get_answer: the agent's one tool for a question that needs an answer
from the web. Research and the quick web answer are plain functions behind
it; the agent never chooses between them.

    1. clarification first (agent/tools/answers/clarify/in_answer.py, on
       numbers where CLARIFY_IN_ANSWER is on), before any score: details
       that change the answer missing -> the questions go to the user
       exactly as returned, once, with a "Just suggest" button; otherwise
       what to assume, and whether it may be an emergency, go into the
       answer's details. A simple fact asks nothing.
    2. then score the complete question (what they asked + their answers)
       once with wi-criticality (criticality/gate.py)
    3. score >= RESEARCH_THRESHOLD, a plan the user asked for (make_plan)
       or a possible emergency -> Exa research (answers/research.py):
       steps, videos, sources, sent to the user exactly as returned; the
       Wi Expert card follows the reply (demo numbers, score >= threshold)
    4. otherwise -> the quick web answer (research/web_search.py), which
       goes back to the agent to reply with
    After an answer to a goal or a bigger request, whatever the score: the
    plan offer [Make it a plan] [No thanks] (answers/plan.py).

Only questions reach the service: greetings, reminders, email, calendar
and food never call get_answer.
"""
import logging
import uuid
from typing import Annotated, Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from wi_super_root.agent.memory import context as memory_context
from wi_super_root.agent.tools.answers import plan, web_search
from wi_super_root.agent.tools.answers import research as _research
from wi_super_root.agent.tools.answers.clarify import in_answer
from wi_super_root.agent.tools.answers.criticality import gate as criticality_gate
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.get_answer")

RESEARCH_ARTIFACT_KIND = "research"
ANSWER_ARTIFACT_KIND = "answer"   # a quick answer sent as it is (with a plan offer after it)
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


async def answer(
    question: str, details: str, config: RunnableConfig, state: dict[str, Any], *, make_plan: bool = False,
) -> tuple[str, dict[str, Any] | None]:
    """get_answer itself, callable from code (reply_to_user sends a too-long
    reply here instead)."""
    user_id = config["configurable"]["user_id"]
    # A second call in the same turn after questions went out: ask nothing,
    # research nothing - the user hasn't answered yet.
    if in_answer.asked_this_turn(state.get("messages") or []):
        logger.info("get_answer", extra={"route": "already_asked"})
        return ALREADY_ASKED, None

    # 1. Clarification first, before any score: whether to ask doesn't
    #    depend on how important the bare question looks.
    check = await _clarify(question, details, state, config)
    if check is not None and check.ask and not make_plan:
        text = check.questions_message()
        logger.info("get_answer", extra={"route": "clarify", "topic": check.topic})
        return text, {"kind": in_answer.CLARIFY_ARTIFACT_KIND, "text": text, "topic": check.topic,
                      "buttons": [plan.JUST_SUGGEST]}
    if check is not None and (note := check.details_note()):
        details = f"{note} {details}".strip()

    # 2. Then the score, on the complete question (what they asked plus their
    #    answers): research and the expert card. A plan the user asked for
    #    and a possible emergency are always researched.
    verdict = await criticality_gate.classify_turn(question, str(state.get("about_user") or ""))
    urgent = check is not None and check.urgent
    deep = criticality_gate.goes_deep(verdict) or make_plan or urgent
    logger.info("get_answer", extra={
        "route": "research" if deep else "quick",
        "score": verdict.score if verdict else None,
        "status": verdict.status if verdict else "not_scored",
        "make_plan": make_plan,
    })

    follow_up = check.follow_up_text() if check is not None else ""
    offer = plan.offer(check.complexity if check else None, urgent, make_plan)
    if make_plan:
        follow_up = await plan.weekly_check_in(
            user_id, str(config["configurable"].get("from_number") or ""), question,
            str(config["configurable"].get("inbound_message_id") or uuid.uuid4().hex),
        )
    if deep:
        text = await _research.research(question, with_profile(details, state.get("profile")), user_id)
        if follow_up:
            text = f"{text}\n\n{follow_up}"
        artifact: dict[str, Any] = {"kind": RESEARCH_ARTIFACT_KIND, "text": text, "question": question}
        if offer:
            artifact["follow_up"] = offer
        return text, artifact
    text = await web_search.quick_answer(
        question, user_id=user_id, tz_name=state.get("timezone"), about_user=about_user(state, details),
    )
    text = f"{text}\n\n{follow_up}" if follow_up else text
    if offer:
        # Sent as it is, with the plan offer after it (the agent can't add buttons).
        return text, {"kind": ANSWER_ARTIFACT_KIND, "text": text, "question": question, "follow_up": offer}
    return text, None


async def _clarify(
    question: str, details: str, state: dict[str, Any], config: RunnableConfig,
) -> in_answer.Check | None:
    """The questions to ask first, or what to assume, on numbers where
    clarification is on. No score needed: an "instant" question (a fact)
    asks nothing."""
    from_number = str(config["configurable"].get("from_number") or "")
    if not in_answer.enabled_for(from_number):
        return None
    return await in_answer.check(question, details, state, user_id=config["configurable"]["user_id"])
