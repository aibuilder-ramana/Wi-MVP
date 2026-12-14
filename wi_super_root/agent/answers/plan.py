"""Buttons around an answer, so the user taps instead of typing:

- "Just suggest" on clarifying questions: Wi assumes what they skip.
- No plan offer after an answer any more (owner, 2026-12-15). Asking for a
  plan in words is get_answer(make_plan=True) - a researched plan, and a
  weekly WhatsApp check-in through the reminders (wi_nudges). The
  [Make it a plan] [No thanks] taps below still work for offers already sent.

A tap comes back as a payload (whatsapp/webhook.py) and reaches the agent
as the words in TAP_MESSAGES, like a typed message.
"""
import logging
import uuid
from datetime import UTC, datetime

from wi_common.config import get_settings as get_data_access_settings

logger = logging.getLogger("wi_super_root.agent.answers.plan")

JUST_SUGGEST = {"id": "clarify:just_suggest", "title": "Just suggest"}
MAKE_PLAN = {"id": "plan:make", "title": "Make it a plan"}
NO_PLAN = {"id": "plan:no", "title": "No thanks"}
CHECK_IN_WHEN = "every Monday at 9am"

# A tap, as the words the agent gets.
TAP_MESSAGES = {
    JUST_SUGGEST["id"]: "Just suggest - go ahead and assume the rest.",
    MAKE_PLAN["id"]: "Yes, make it a plan Wi tracks with me.",
    NO_PLAN["id"]: "No thanks, I don't need a plan.",
}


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
