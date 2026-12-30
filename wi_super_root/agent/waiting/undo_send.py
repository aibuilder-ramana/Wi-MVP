"""Undo for email: a "yes" to an email draft doesn't send at once. Wi says
"Sending to X in 20 seconds" with [Undo]; the email goes when the window
ends - Gmail's Undo Send pattern (5-30 s). No assistant researched offers
undo after an action (docs/agent/WI_AGENT_WEAKNESSES_AND_IMPROVEMENTS.md, P4).

    queue()       the yes: the draft gets send_at (and stays waiting, so
                  Undo - a tap, or "wait don't send it" - can reach it)
    undo()        before send_at: cancelled, nothing sent; after: too late
    send_due()    at send_at: claimed under the row lock (store.claim) and
                  sent, then "Sent ..." to the user and into the chat
    sweep()       every minute (whatsapp/recovery.py): anything whose
                  send_at has passed - a restart during the window loses
                  nothing; the row lock stops the timer and the sweep both
                  sending it

AGENT_UNDO_SEND_SECONDS (default 20; 0 sends at once, as before).
"""
import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from wi_common.db.models import PendingActionStatus, PendingAgentAction, User
from wi_common.db.session import db_manager
from wi_super_root import telemetry
from wi_super_root.agent.connections.google import GoogleUnavailable
from wi_super_root.agent.tools.google.requests import EMAIL_UNKNOWN
from wi_super_root.agent.waiting import open_items
from wi_super_root.agent.waiting import store as pending
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.waiting.undo_send")

UNDO_ANSWER = "u"
KIND = "send_email"
# The queued email stays waiting this long after send_at, so a late Undo
# gets "too late" (not "nothing waiting") and the sweep can still find it.
GRACE = timedelta(minutes=10)
UNDONE = "Okay - I didn't send it."
TOO_LATE = "Too late - it was already sent."
ON_ITS_WAY = "It's already on its way - tap Undo to stop it."
NOTHING_TO_UNDO = "There's no email on its way to undo."

_timers: set[asyncio.Task[None]] = set()


def window_seconds() -> int:
    return get_settings().agent.undo_send_seconds


def queued(action: PendingAgentAction) -> bool:
    return action.kind == KIND and bool((action.payload or {}).get("send_at"))


async def queue(action: PendingAgentAction, from_number: str) -> tuple[str, dict[str, Any]]:
    """The yes: the claimed draft (its session still open, locked) gets
    send_at; the caller's session commits it. A timer sends it then."""
    seconds = window_seconds()
    send_at = datetime.now(UTC) + timedelta(seconds=seconds)
    action.payload = {**(action.payload or {}), "send_at": send_at.isoformat(), "from_number": from_number}
    action.expires_at = max(action.expires_at, send_at + GRACE)
    _schedule(action.id, seconds)
    telemetry.email_undo.add(1, {"outcome": "queued"})
    ref = pending.ref(action)
    text = f"Sending to {action.payload.get('to')} in {seconds} seconds."
    return text, {"kind": "draft", "text": text, "buttons": [open_items.button(ref, UNDO_ANSWER, "Undo")]}


async def undo(user_id: uuid.UUID, item_ref: str) -> str:
    """Undo, typed or tapped: before send_at the email is never sent."""
    async with db_manager.session() as session:
        row = (await session.execute(
            select(PendingAgentAction).where(PendingAgentAction.user_id == user_id, PendingAgentAction.kind == KIND)
            .order_by(PendingAgentAction.created_at.desc())
        )).scalars().all()
        action = next((a for a in row if pending.ref(a) == item_ref or str(a.id) == item_ref), None)
        if action is None or not queued(action):
            return NOTHING_TO_UNDO
        claimed = await pending.claim(session, action)
        if claimed is None:
            telemetry.email_undo.add(1, {"outcome": "too_late"})
            if (action.executed_result or {}).get("outcome") == "unconfirmed":
                return EMAIL_UNKNOWN
            return TOO_LATE if action.status == PendingActionStatus.EXECUTED else "That email isn't being sent."
        claimed.status = PendingActionStatus.CANCELLED
        claimed.payload = {**(claimed.payload or {}), "undone": True}
        await session.commit()
    telemetry.email_undo.add(1, {"outcome": "undone"})
    return UNDONE


async def send_due(action_id: uuid.UUID, now: datetime | None = None) -> str | None:
    """Sends it if it is still queued and its time has come - under the row
    lock, so the timer and the sweep can't both send. The text sent, or None."""
    from wi_super_root.agent.waiting.drafts import _executors  # noqa: PLC0415 - drafts imports this module
    async with db_manager.session() as session:
        action = await session.get(PendingAgentAction, action_id)
        if action is None or not queued(action):
            return None
        claimed = await pending.claim(session, action)
        if claimed is None or not queued(claimed) or datetime.fromisoformat(claimed.payload["send_at"]) > (now or datetime.now(UTC)):
            return None
        user_id, from_number = claimed.user_id, str(claimed.payload.get("from_number") or "")
        text, _ = await _executors()[KIND](claimed, session, user_id)
        if claimed.status == PendingActionStatus.PENDING:
            # The request never went to Gmail. Stop the countdown, preserve
            # the draft and require another explicit yes after recovery.
            claimed.payload = {k: v for k, v in claimed.payload.items() if k not in ("send_at", "from_number")}
            if text == GoogleUnavailable.CHANGED.value:
                claimed.status = PendingActionStatus.CANCELLED
            else:
                claimed.expires_at = max(claimed.expires_at, datetime.now(UTC) + GRACE)
                text = f"I didn't send the email. {text} Your draft is saved. Confirm it again when you're ready."
            outcome = "failed"
        elif claimed.status == PendingActionStatus.EXECUTED:
            outcome = "sent"
        else:
            outcome = (claimed.executed_result or {}).get("outcome", "failed")
            if outcome == "rejected":
                text = f"I didn't send the email. {text}"
        await session.commit()
    telemetry.email_undo.add(1, {"outcome": outcome})
    await _tell(user_id, from_number, text)
    return text


async def sweep(now: datetime | None = None) -> int:
    """Every queued email whose send_at has passed (after a restart): sent."""
    now = now or datetime.now(UTC)
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(PendingAgentAction.id, PendingAgentAction.payload).where(
                PendingAgentAction.kind == KIND, PendingAgentAction.status == PendingActionStatus.PENDING)
        )).all()
    due = [row_id for row_id, payload in rows
           if (payload or {}).get("send_at") and datetime.fromisoformat(payload["send_at"]) <= now]
    sent = 0
    for action_id in due:
        try:
            sent += await send_due(action_id, now) is not None
        except Exception:
            logger.error("sending a queued email failed", exc_info=True)
    return sent


def _schedule(action_id: uuid.UUID, seconds: int) -> None:
    async def later() -> None:
        await asyncio.sleep(seconds)
        try:
            await send_due(action_id)
        except Exception:
            logger.error("sending a queued email failed; the sweep retries", exc_info=True)

    task = asyncio.create_task(later())
    _timers.add(task)
    task.add_done_callback(_timers.discard)


async def _tell(user_id: uuid.UUID, from_number: str, text: str) -> None:
    """"Sent the email to X." - on WhatsApp, and into the chat so the next
    turn knows. Best effort: the email is sent either way."""
    from wi_super_root.agent.graph import record_assistant_message  # noqa: PLC0415 - graph imports drafts
    from wi_super_root.whatsapp.send import send_text_message  # noqa: PLC0415 - whatsapp imports the agent
    with contextlib.suppress(Exception):
        if not from_number:
            async with db_manager.session() as session:
                user = await session.get(User, user_id)
                from_number = (user.phone_number or "") if user is not None else ""
        if from_number:
            await asyncio.to_thread(send_text_message, from_number, text)
            await record_assistant_message(user_id, from_number, text)
