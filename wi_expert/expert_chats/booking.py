"""Book a call straight from Wi's expert card (owner, 2026-12-19): the booking
sheet over the main chat, with no trip through the expert chat.

    POST /api/experts/{expert_id}/book   {duration_minutes, starts_at, note}

One step: the chat with this expert is opened (or reused), the note - the
user's question, as they edited it in the sheet - becomes their message, which
the expert sees, and the time is booked through the same path as a time picked
in the chat (consultation.pick: the expert's lock, both calendars, the booking
job, the invites and WhatsApp messages). No twin reply: the user asked for a
call, not another answer, so the chat's first reply is marked as taken.

A question an expert card held in this chat (suggest.py) is replaced by the
note: only its author ever saw it. 409 `slot_taken` when the time is no longer
free (the sheet then shows fresh times); 422 `invalid_offering` for a length
the expert doesn't offer.
"""
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import ExpertChat, ExpertChatMessage, ExpertOffering, User
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_calendar import google as google_calendar
from wi_expert.expert_calendar import jobs as booking_jobs
from wi_expert.expert_calendar.slots import Interval
from wi_expert.expert_onboarding.router import fail

from ..auth import CurrentUser
from . import actions, consultation, events, service
from .access import load_chat_for
from .deps import require_chats_enabled

logger = logging.getLogger("wi_expert.expert_chats.booking")

router = APIRouter(tags=["expert-booking"], dependencies=[Depends(require_chats_enabled)])

# How far ahead a requested time is looked for among the expert's free times.
_SEARCH = 400
BOOKED_FROM_CARD = "Booked from Wi"


class BookIn(BaseModel):
    duration_minutes: int = Field(gt=0, le=240)
    starts_at: datetime
    note: str = Field(min_length=1, max_length=service.QUESTION_MAX_CHARS)


class BookOut(BaseModel):
    chat_id: str
    consultation_id: str | None
    starts_at: str
    duration_minutes: int


async def _google_busy(expert_id: uuid.UUID) -> list[Interval]:
    """The expert's Google busy times, read before any lock (a slow Google never
    holds one). 503 `calendar_unavailable` when it can't be read."""
    if not get_settings().app.expert_calendar_enabled:
        return []
    async with db_manager.session() as session:
        try:
            return await google_calendar.busy_for_booking(session, expert_id, datetime.now(UTC))
        except google_calendar.CalendarUnreadable:
            fail(503, "calendar_unavailable")


@router.post("/api/experts/{expert_id}/book", response_model=BookOut)
async def book(expert_id: str, body: BookIn, user: User = CurrentUser) -> BookOut:
    try:
        expert_uuid = uuid.UUID(expert_id)
    except ValueError:
        fail(404, "expert_not_found")
    starts_at = body.starts_at if body.starts_at.tzinfo else body.starts_at.replace(tzinfo=UTC)
    google_busy = await _google_busy(expert_uuid)
    now = datetime.now(UTC)
    async with db_manager.session() as session:
        offered = await session.scalar(select(ExpertOffering.id).where(
            ExpertOffering.expert_id == expert_uuid, ExpertOffering.duration_minutes == body.duration_minutes))
        if offered is None:
            fail(422, "invalid_offering", field="duration_minutes")
        # Only one of the expert's free times, checked again under their lock by pick().
        free = await consultation._free_slots(session, expert_uuid, body.duration_minutes, now, want=_SEARCH,
                                              google_busy=google_busy)
        if not any(abs((slot - starts_at).total_seconds()) < 1 for slot in free):
            fail(409, "slot_taken")
        try:
            opened_chat = await _chat_with_note(session, user.id, expert_uuid, body.note.strip())
        except service.OpenChatError as error:
            fail(error.status, error.code)
        access = await load_chat_for(session, user, opened_chat.id, lock=True)
        chat = access.chat
        user_zone = await session.scalar(select(User.timezone).where(User.id == user.id))
        expert_zone, _market = await consultation._expert_zone_and_market(session, chat)
        zone = consultation.resolve_zone(user_zone, expert_zone)
        slots = actions.new_message(chat.id, sender="system", kind="slots", body=BOOKED_FROM_CARD, meta={
            "duration": body.duration_minutes, "timezone": zone, "picked": None,
            "options": consultation._options([starts_at], zone),
        })
        await actions.save_messages(session, [slots])
        await session.flush()
        outcome = await consultation.pick(session, access, slots.id, "slot-1", google_busy=google_busy)
        if isinstance(outcome, consultation.PickConflict):
            # Taken between the check and the lock: nothing of this booking is kept.
            await session.rollback()
            fail(409, "slot_taken")
        note = (await session.execute(
            select(ExpertChatMessage).where(ExpertChatMessage.chat_id == chat.id, ExpertChatMessage.sender == "user")
            .order_by(ExpertChatMessage.seq.desc()).limit(1)
        )).scalar_one()
        saved = [note, outcome.slots, outcome.booked]
        out = BookOut(chat_id=str(chat.id), starts_at=starts_at.isoformat(), duration_minutes=body.duration_minutes,
                      consultation_id=str(outcome.consultation.id) if outcome.consultation else None)
        expert_user_id = access.expert_user_id
    # After the commit: the expert sees the note and the booking; no twin turn.
    for message in saved:
        await events.safely("message", events.message_saved(chat.id, message))
    if outcome.consultation is not None:
        booking_jobs.kick()
        await events.safely("consultation_changed", events.consultation_changed(
            expert_user_id, out.consultation_id or "", out.chat_id, "booked", also_user_id=user.id))
    logger.info("call booked from the card", extra={"chat_id": out.chat_id, "expert_id": str(expert_uuid)})
    return out


async def _chat_with_note(session: AsyncSession, user_id: uuid.UUID, expert_id: uuid.UUID, note: str) -> ExpertChat:
    """The chat with the note as the user's message (visible to the expert); a
    question a card held there is dropped (the note replaces it), and the
    twin's first reply is marked taken so landing in the chat never starts it."""
    existing = await session.scalar(select(ExpertChat.id).where(
        ExpertChat.user_id == user_id, ExpertChat.expert_id == expert_id))
    if existing is not None:
        await session.execute(delete(ExpertChatMessage).where(
            ExpertChatMessage.chat_id == existing, ExpertChatMessage.status == "held"))
    opened = await service.open_chat_with_message(session, user_id, expert_id, note)
    if opened.chat.first_reply_at is None:
        opened.chat.first_reply_at = func.now()
    await session.flush()
    return opened.chat
