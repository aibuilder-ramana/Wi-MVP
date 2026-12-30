"""Book a consultation straight from Wi's expert card (owner, 2026-12-19): the booking
sheet over the main chat, with no trip through the expert chat.

    GET  /api/experts/{expert_id}/booking-options   lengths and free times, with Google's busy times
    POST /api/experts/{expert_id}/book
         {duration_minutes, starts_at (with its offset), note, suggestion_id?, booking_key?}

One step: the chat with this expert is opened (or reused), the note - the
user's question, as they edited it in the sheet - becomes their message, which
the expert sees, and the time is booked through the same path as a time picked
in the chat (consultation.pick: the expert's lock, both calendars, the booking
job, the invites and WhatsApp messages). No twin reply: the user asked for a
call, not another answer, so the chat's first reply is marked as taken.

From a card (`suggestion_id`, owner 2026-12-20): only that card's held question
is replaced by the note - other cards' questions stay held - and the booking
remembers the card, so only that card says "Booked" and the report counts it
once. `booking_key`: a retried request (double click, lost response) returns
the booking it already made. At most MAX_UPCOMING calls per user and expert.

409 `slot_taken` (the sheet then reloads the times), 409 `too_many_bookings`,
422 `invalid_offering`, 404 `suggestion_not_found`.
"""
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertChatMessage, ExpertConsultation, ExpertOffering, ExpertSuggestion, User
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
from .expert_profile import format_price
from .schemas import OfferingOut

logger = logging.getLogger("wi_expert.expert_chats.booking")

router = APIRouter(tags=["expert-booking"], dependencies=[Depends(require_chats_enabled)])

# How far ahead a requested time is looked for among the expert's free times.
_SEARCH = 400
BOOKED_FROM_CARD = "Booked from Wi"
# Upcoming calls one user may hold with one expert (owner, 2026-12-20).
MAX_UPCOMING = 3
# Free times the sheet offers per call length.
OPTION_TIMES = 3


class BookIn(BaseModel):
    duration_minutes: int = Field(gt=0, le=240)
    starts_at: AwareDatetime          # with its offset: a bare time is refused, never guessed as UTC
    note: str = Field(min_length=1, max_length=service.QUESTION_MAX_CHARS)
    suggestion_id: uuid.UUID | None = None
    booking_key: str | None = Field(default=None, min_length=8, max_length=64)


class OptionTime(BaseModel):
    starts_at: str


class BookingOptions(BaseModel):
    """What the sheet offers: the expert's call lengths (with prices) and, for
    each, the next free times - with their Google Calendar taken into account,
    unlike the public page, so a time shown here is one Book can take."""
    offerings: list[OfferingOut]
    open_times_by_length: dict[str, list[OptionTime]]


class BookOut(BaseModel):
    chat_id: str
    consultation_id: str | None
    starts_at: str
    duration_minutes: int


def _out(c: ExpertConsultation) -> BookOut:
    return BookOut(chat_id=str(c.chat_id), consultation_id=str(c.id), starts_at=c.starts_at.isoformat(),
                   duration_minutes=c.duration_minutes)


async def _existing(session: AsyncSession, user: User, key: str | None) -> BookOut | None:
    """The booking this key already made, if any (a retried request)."""
    if key is None:
        return None
    found = (await session.execute(select(ExpertConsultation).where(
        ExpertConsultation.user_id == user.id, ExpertConsultation.booking_key == key))).scalar_one_or_none()
    return _out(found) if found is not None else None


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


@router.get("/api/experts/{expert_id}/booking-options", response_model=BookingOptions)
async def booking_options(expert_id: str, user: User = CurrentUser) -> BookingOptions:
    """The booking sheet's lengths and times (signed in: it reads the expert's
    Google Calendar, which the public page never does)."""
    try:
        expert_uuid = uuid.UUID(expert_id)
    except ValueError:
        fail(404, "expert_not_found")
    google_busy = await _google_busy(expert_uuid)
    now = datetime.now(UTC)
    async with db_manager.session() as session:
        expert = await session.get(Expert, expert_uuid)
        if expert is None or expert.lifecycle == "onboarding" or expert.blocked_reason is not None:
            fail(404, "expert_not_found")
        offerings = list((await session.execute(select(ExpertOffering).where(
            ExpertOffering.expert_id == expert_uuid).order_by(ExpertOffering.duration_minutes))).scalars())
        times = {
            str(o.duration_minutes): [OptionTime(starts_at=start.isoformat()) for start in await consultation._free_slots(
                session, expert_uuid, o.duration_minutes, now, want=OPTION_TIMES, google_busy=google_busy)]
            for o in offerings
        }
    return BookingOptions(
        offerings=[OfferingOut(duration_minutes=o.duration_minutes, price=format_price(o.price_minor, o.currency),
                               price_minor=o.price_minor, currency=o.currency) for o in offerings],
        open_times_by_length=times)


@router.post("/api/experts/{expert_id}/book", response_model=BookOut)
async def book(expert_id: str, body: BookIn, user: User = CurrentUser) -> BookOut:  # noqa: C901, PLR0915 - one booking, in order
    try:
        expert_uuid = uuid.UUID(expert_id)
    except ValueError:
        fail(404, "expert_not_found")
    starts_at = body.starts_at.astimezone(UTC)
    google_busy = await _google_busy(expert_uuid)
    now = datetime.now(UTC)
    async with db_manager.session() as session:
        # One booking at a time per user and expert (Codex review, 2026-12-20): the key,
        # the card and the limit below are checked and the call booked under this lock,
        # so parallel requests can't both pass. Not the chat or expert row: the chat's own
        # time picker locks those in the other order.
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                              {"k": f"book:{user.id}:{expert_uuid}"})
        if (done := await _existing(session, user, body.booking_key)) is not None:
            return done
        offered = await session.scalar(select(ExpertOffering.id).where(
            ExpertOffering.expert_id == expert_uuid, ExpertOffering.duration_minutes == body.duration_minutes))
        if offered is None:
            fail(422, "invalid_offering", field="duration_minutes")
        card = None
        if body.suggestion_id is not None:
            card = await session.get(ExpertSuggestion, body.suggestion_id)
            if card is None or card.user_id != user.id or card.expert_id != expert_uuid:
                fail(404, "suggestion_not_found")
            # One call per card: booking from it again (a reopened sheet, a lost response)
            # returns the call it already booked.
            booked = (await session.execute(select(ExpertConsultation).where(
                ExpertConsultation.suggestion_id == card.id, ExpertConsultation.status == "booked")
                .limit(1))).scalar_one_or_none()
            if booked is not None:
                return _out(booked)
        upcoming = await session.scalar(select(func.count()).select_from(ExpertConsultation).where(
            ExpertConsultation.user_id == user.id, ExpertConsultation.expert_id == expert_uuid,
            ExpertConsultation.status == "booked", ExpertConsultation.starts_at > now))
        if (upcoming or 0) >= MAX_UPCOMING:
            fail(409, "too_many_bookings", limit=MAX_UPCOMING)
        # Only one of the expert's free times, checked again under their lock by pick().
        free = await consultation._free_slots(session, expert_uuid, body.duration_minutes, now, want=_SEARCH,
                                              google_busy=google_busy)
        if not any(abs((slot - starts_at).total_seconds()) < 1 for slot in free):
            fail(409, "slot_taken")
        try:
            note = await _note_in_chat(session, user.id, expert_uuid, body.note.strip(), card)
        except service.OpenChatError as error:
            fail(error.status, error.code)
        access = await load_chat_for(session, user, note.chat_id, lock=True)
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
        if outcome.consultation is not None:
            outcome.consultation.suggestion_id = card.id if card is not None else None
            outcome.consultation.booking_key = body.booking_key
            await session.flush()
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
    logger.info("call booked from the card", extra={"chat_id": out.chat_id, "expert_id": str(expert_uuid),
                                                    "from_card": card is not None})
    return out


async def _note_in_chat(session: AsyncSession, user_id: uuid.UUID, expert_id: uuid.UUID, note: str,
                        card: ExpertSuggestion | None) -> ExpertChatMessage:
    """The note as the user's message in their chat with the expert (visible to
    the expert). From a card, only that card's held question is dropped (the note
    replaces it); questions other cards hold stay held. The twin's first reply is
    marked taken so landing in the chat never starts it."""
    if card is not None and card.held_message_id is not None:
        await session.execute(delete(ExpertChatMessage).where(
            ExpertChatMessage.id == card.held_message_id, ExpertChatMessage.status == "held"))
    opened = await service.open_chat_with_message(session, user_id, expert_id, note)
    if opened.chat.first_reply_at is None:
        opened.chat.first_reply_at = func.now()
    await session.flush()
    return opened.message
