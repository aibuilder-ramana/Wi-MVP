"""Thin LangGraph adapter for the in-process wi_nudges package (reminders). All behavior (parsing times, the
lifecycle, confirmations, idempotency) lives in wi_nudges; this only maps
the model's typed envelope in and the reply out.

return_direct + an artifact: the tool's reply is the exact text/buttons
sent to the user (the model never rewords a confirmed time) and
graph.ainvoke_agent reads it from the ToolMessage artifact.
"""
import asyncio
import logging
from datetime import UTC, datetime, timezone
from typing import Any, Literal, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from llm_gateway.clients import acomplete
from llm_gateway.usage import LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_nudges import NudgeCommand, NudgeContext, NudgeReply, NudgeStatus
from wi_nudges.schemas import Setting
from wi_nudges.service import handle_command
from wi_super_root.agent.llm import fast_client

logger = logging.getLogger("wi_super_root.agent.tools.reminders")

# Reminders and nudges arrive on WhatsApp; a website account adds its number first.
REGISTER_NUMBER_FOR_REMINDERS = (
    "Reminders come to you on WhatsApp. Add your WhatsApp number under Channels "
    "(https://beta.getwi.app/channels) and I'll set this one up."
)

REMINDER_ARTIFACT_KIND = "reminder_reply"


JSON_MODE = {"type": "json_object"}


async def _llm_complete(system: str, user: str, usage: LLMUsage) -> str:
    """The narrow call wi_nudges reads a time phrase with (wi_nudges/
    reading.py): the fast model, JSON out, under the daily budget. It never
    returns a timestamp - code places the fields and checks them."""
    return await acomplete(fast_client(usage), system, user, 300, JSON_MODE, 0.0)


def artifact(reply: NudgeReply) -> dict[str, Any]:
    return {"kind": REMINDER_ARTIFACT_KIND, **reply.model_dump(mode="json")}


@tool(response_format="content_and_artifact", return_direct=True)
async def manage_reminders(  # noqa: PLR0913 - LangChain @tool: the parameters are the tool schema the model fills
    action: Literal[
        "create", "list", "modify", "snooze", "complete", "cancel", "skip", "pause", "resume", "undo",
        "settings", "unknown",
    ],
    request: str,
    config: RunnableConfig,
    title: str | None = None,
    kind: Literal["todo", "event", "task"] = "todo",
    when_text: str | None = None,
    target_text: str | None = None,
    scope: Literal["occurrence", "series", "all", "unspecified"] = "unspecified",
    setting: Setting | None = None,
    why: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Create and manage the user's reminders ("nudges") that Wi sends them
    on WhatsApp. Use for "remind me to...", "nudge me...", "don't let me
    forget...", and for managing existing reminders: list them, move,
    snooze, finish, skip, cancel, undo, or change reminder settings (time
    zone, hiding reminder text, "stop messaging me"). NOT for putting an
    event on the user's calendar or inviting people (use draft_create_event).

    Fill the envelope from the user's own words - NEVER compute a date or
    timestamp yourself:
    - action: create | list (also "why did you remind me") | modify (move/retitle) | snooze | complete (done/got it) | cancel | skip (skip this occurrence of a repeating reminder) | pause / resume (stop or restart ONE reminder or series; "stop messaging me" for everything is settings) | undo (undo or reopen) | settings | unknown. (A yes, no or choice in answer to a reminder question is handled without you, not with this tool.)
    - request: the user's message, verbatim.
    - title: for create/modify - short wording of what to remind about, without the time ("call Mom", "pay rent").
    - kind: "event" for appointments/meetings/flights the user just wants a heads-up about (ends with "Got it"), "todo" for things to do (ends with "Done"), "task" when the user wants Wi to DO something at that time and send the result ("every weekday at 8am, tell me what needs my attention", "tomorrow at 9, summarize my unread emails", "every Friday at 5, list my meetings next week") - title is then the request itself WITHOUT the time ("tell me what needs my attention today", "summarize my unread emails"), and the time goes in when_text as usual.
    - when_text: the time phrase exactly as said ("tomorrow at 3", "every Friday at 5pm", "in 2 hours", "Pacific" when answering a time-zone question). Include a stated zone/city ("9am in London").
    - target_text: which existing reminder - the number from a list ("3"), words from its title, or "all". Leave empty for "it"/"that one".
    - scope: "series" for "all future", "occurrence" for "just this one", "all" for everything, else "unspecified".
    - setting: for settings, what to change: time_zone (a new zone, or the answer to "what time zone are you in?" - put the place in when_text), reminders_off ("stop messaging me") / reminders_on, hide_text (reminders without their text) / show_text, promises_off / promises_on ("stop suggesting promises"), deadlines_off / deadlines_on.
    - why: for list, true when they ask why Wi reminded them.

    The reply is sent to the user exactly as returned - call this tool
    alone (not in the same step as another tool), once per reminder, and
    do not add anything after it.
    """
    user_id = config["configurable"]["user_id"]
    from_number = str(config["configurable"].get("from_number") or "")
    inbound_message_id = config["configurable"].get("inbound_message_id")

    if not from_number:
        # A website account with no WhatsApp number yet: reminders are delivered on WhatsApp.
        needs_number = NudgeReply(status=NudgeStatus.TEMPORARILY_UNAVAILABLE, text=REGISTER_NUMBER_FOR_REMINDERS)
        return needs_number.text, artifact(needs_number)
    if not get_data_access_settings().feature_flags.nudges_enabled_for(from_number):
        unavailable = NudgeReply(status=NudgeStatus.TEMPORARILY_UNAVAILABLE, text="Reminders aren't available on this number yet.")
        return unavailable.text, artifact(unavailable)

    try:
        reply = await handle_command(
            NudgeContext(user_id, from_number, inbound_message_id, datetime.now(UTC)),
            NudgeCommand(
                action=action, request=request, title=title, kind=kind, when_text=when_text,
                target_text=target_text, scope=scope, setting=setting, why=why,
            ),
            llm_complete=_llm_complete,
        )
    except Exception:
        # A save failure must never read as "reminder set".
        logger.exception("manage_reminders failed", extra={"user_id": str(user_id), "action": action})
        reply = NudgeReply(
            status=NudgeStatus.TEMPORARILY_UNAVAILABLE,
            text="I couldn't do that just now - nothing was changed. Please try again in a moment.",
        )
    return reply.text, artifact(reply)
