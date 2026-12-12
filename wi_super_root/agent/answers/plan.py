"""Buttons around an answer, so the user taps instead of typing:

- "Just suggest" on clarifying questions: Wi assumes what they skip.
- After an answer to a goal or a bigger request (clarification's complexity
  goal / multi_step), whatever its criticality score: "Want to turn this
  into a plan Wi tracks with you?" [Make it a plan] [No thanks].
- "Make it a plan": get_answer(make_plan=True) - a researched plan, and a
  weekly WhatsApp check-in through the reminders (wi_nudges).

A tap comes back as a payload (whatsapp/webhook.py) and reaches the agent
as the words in TAP_MESSAGES, like a typed message.
"""
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from wi_common.config import get_settings as get_data_access_settings

logger = logging.getLogger("wi_super_root.agent.answers.plan")

JUST_SUGGEST = {"id": "clarify:just_suggest", "title": "Just suggest"}
MAKE_PLAN = {"id": "plan:make", "title": "Make it a plan"}
NO_PLAN = {"id": "plan:no", "title": "No thanks"}
OFFER_TEXT = "Want to turn this into a plan Wi tracks with you?"
PLAN_COMPLEXITIES = ("goal", "multi_step")
CHECK_IN_WHEN = "every Monday at 9am"

# A tap, as the words the agent gets.
TAP_MESSAGES = {
    JUST_SUGGEST["id"]: "Just suggest - go ahead and assume the rest.",
    MAKE_PLAN["id"]: "Yes, make it a plan Wi tracks with me.",
    NO_PLAN["id"]: "No thanks, I don't need a plan.",
}


def offer(complexity: str | None, urgent: bool, make_plan: bool) -> dict[str, Any] | None:
    """The plan offer after an answer, or None: only for goals and bigger
    requests, never for an emergency or when the answer already is the plan."""
    if make_plan or urgent or complexity not in PLAN_COMPLEXITIES:
        return None
    return {"text": OFFER_TEXT, "buttons": [MAKE_PLAN, NO_PLAN]}


def _title(question: str) -> str:
    words = " ".join(question.split())
    return words if len(words) <= 60 else words[:57].rstrip() + "..."


async def weekly_check_in(user_id: uuid.UUID, from_number: str, question: str, request_key: str) -> str:
    """A weekly WhatsApp check-in on the plan (wi_nudges' own reply), or ""
    when reminders aren't on for this number or it couldn't be set."""
    if not from_number or not get_data_access_settings().feature_flags.nudges_enabled_for(from_number):
        return ""
    from wi_nudges.schemas import NudgeCommand, NudgeContext  # noqa: PLC0415 - wi_nudges only when used
    from wi_nudges.service import handle_command  # noqa: PLC0415

    title = f"Check in on your plan: {_title(question)}"
    try:
        reply = await handle_command(
            NudgeContext(user_id, from_number, f"plan:{request_key}", datetime.now(UTC)),
            NudgeCommand(action="create", request=f"{CHECK_IN_WHEN} remind me to {title}", title=title,
                         kind="todo", when_text=CHECK_IN_WHEN),
        )
    except Exception:
        logger.exception("plan check-in failed", extra={"user_id": str(user_id)})
        return ""
    return str(reply.text)
