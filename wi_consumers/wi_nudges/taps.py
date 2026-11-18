"""Button taps - handled before the model ever sees them. A tap carries a
short immutable payload (see payloads.py); it is valid if its action is
legal from the occurrence's CURRENT state, so an old message's "Done"
still works after a snooze and a repeated tap is a harmless no-op.
"""
import uuid
from datetime import datetime, time, timedelta
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import OccurrenceState

from . import commands, payloads, presentation
from . import repository as repo
from .common import Target, reply, set_focus
from .schemas import NudgeContext, NudgeReply, NudgeStatus
from .state_machine import Event
from .time_rules import localize

S = NudgeStatus
LlmComplete = Callable[[str, str], Awaitable[str]] | None
_NOT_FOUND = "I can't find that reminder any more."
_SNOOZABLE = (OccurrenceState.OPEN.value, OccurrenceState.SNOOZED.value, OccurrenceState.SCHEDULED.value)


async def handle(
    session: AsyncSession, ctx: NudgeContext, payload: payloads.Payload, llm_complete: LlmComplete = None,
) -> NudgeReply:
    if payload.action == "cf":
        try:
            pending = await repo.get_pending(session, uuid.UUID(payload.id), for_update=True)
        except ValueError:
            pending = None
        if pending is None or pending.user_id != ctx.user_id:
            return reply(S.NOT_FOUND, "That question is no longer valid - just ask me again.")
        return await commands.resolve_pending(session, ctx, pending, payload.arg or "y", llm_complete)

    try:
        occurrence_id = uuid.UUID(payload.id)
    except ValueError:
        return reply(S.NOT_FOUND, _NOT_FOUND)

    if payload.action == "undo":
        return await commands.restore_found(session, ctx, occurrence_id, reopen=False)

    found = await repo.get_occurrence(session, occurrence_id, for_update=True)
    # Ownership: a payload only ever acts on the sender's own occurrence.
    if found is None or found[0].user_id != ctx.user_id:
        return reply(S.NOT_FOUND, _NOT_FOUND)
    target = Target(*found)
    occurrence, nudge = target.occurrence, target.nudge

    if payload.action in ("done", "ack"):
        event = Event.ACK if (payload.action == "ack" or nudge.kind == "event") else Event.DONE
        return await commands.close_target(session, ctx, target, event)

    if payload.action == "skip":
        if not nudge.recurrence:
            return reply(S.CONFLICT, "That's a one-time reminder - say \"cancel\" to drop it, or tell me a new time.")
        return await commands.close_target(session, ctx, target, Event.SKIP, reason="skipped")

    if payload.action == "ask":
        set_focus(session, ctx, occurrence)
        title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
        return reply(
            S.COMPLETED,
            f"What would you like to do with \"{title}\"? You can say \"move it to 5pm\", \"snooze it an hour\", "
            "\"done\", or ask me anything about it.",
            None, nudge.id, [occurrence.id],
        )

    if occurrence.state not in _SNOOZABLE:
        title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
        return reply(S.CONFLICT, f"\"{title}\" is {occurrence.state.lower()} now - nothing to snooze.", None, nudge.id, [occurrence.id])

    if payload.action == "snz":
        set_focus(session, ctx, occurrence)
        title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
        return reply(
            S.NEEDS_CLARIFICATION, f"Snooze \"{title}\" until when? Tap one, or type a time.",
            presentation.snooze_buttons(str(occurrence.id), bool(nudge.recurrence)), nudge.id, [occurrence.id],
        )

    if payload.action == "snzto":
        if payload.arg == "pick":
            set_focus(session, ctx, occurrence)
            return reply(S.NEEDS_CLARIFICATION, "What time? (For example \"tomorrow 5pm\" or \"in 3 hours\".)",
                         None, nudge.id, [occurrence.id])
        if payload.arg == "1h":
            until = ctx.now + timedelta(hours=1)
        elif payload.arg == "tm9":
            tz = ZoneInfo(nudge.tz)
            tomorrow = ctx.now.astimezone(tz).date() + timedelta(days=1)
            until = localize(datetime.combine(tomorrow, time(9, 0)), tz)
        else:
            return reply(S.NOT_FOUND, "I don't recognise that snooze option.")
        return commands.apply_snooze(session, ctx, target, until)

    return reply(S.NOT_FOUND, _NOT_FOUND)
