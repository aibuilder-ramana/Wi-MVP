"""The simulated one-to-one consultation. Nothing real is charged: with
EXPERT_CALENDAR_ENABLED, the times come from the expert's availability and
every pick writes a row in `expert_consultations`.

    start()    the user picked one of the expert's consultations: Wi's
               pending bubble is saved inside the request (the spinner)
    finish()   about a second later, in the background: the bubble becomes a
               FIXED text (no model) and a `slots` message follows with three
               free times (availability) or the fixed business-day times
    pick()     the user taps a time: with the flag, the consultation is
               revalidated under the expert's lock and saved; a taken time is
               a 409 `slot_taken` plus a fresh proposal

These messages are the app's, not the twin's (`sender="system"` with kind
`text` / `slots`): booking is a function of the app, not an answer, so it never
counts as a twin turn and works with the twin paused or finished. In the chat
the app signs them like the twin, in the expert's name (Martin, 2026-12-11;
until then they were signed "Wi"). Without availability, the times are the next three
business days at 10:00, 15:00 and 17:00 in the user's time zone (else the
expert's, else UTC). With availability they are the first free times in the
expert's saved zone, shown in the user's zone. Callers own the session and
run `hooks.notify_saved` after the commit. Never log message text.
"""
import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from functools import partial
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    Expert,
    ExpertAvailability,
    ExpertChat,
    ExpertChatMessage,
    ExpertConsultation,
    ExpertOffering,
    ExpertTimeOff,
    User,
)
from wi_common.db.session import db_manager
from wi_common.utils.timezones import valid_timezone
from wi_expert.config import get_settings
from wi_expert.expert_calendar import google
from wi_expert.expert_calendar.slots import Availability, DateRange, Interval, free_slots
from wi_expert.expert_onboarding.router import fail

from . import actions, hooks, twin
from .access import ChatAccess

logger = logging.getLogger("wi_expert.expert_chats.consultation")

CONSULTATION_DELAY_SECONDS = 1.0
# One invented option per business day: the first day at 10:00, the second at 15:00, the third at 17:00.
SLOT_TIMES = (time(10, 0), time(15, 0), time(17, 0))
FALLBACK_ZONE = "UTC"
# An expert with no zone of their own: their market's (D7). The US spans zones; Eastern is the default guess.
MARKET_ZONES = {"IN": "Asia/Kolkata", "US": "America/New_York"}
SLOTS_BODY = "Pick the time that suits you best."
SLOT_TAKEN_BODY = "That time was just taken. Here are new times."
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
HORIZON_DAYS = 14


@dataclass
class PickBooked:
    """The two messages of a successful pick and the consultation row (when
    the calendar flag was on)."""
    slots: ExpertChatMessage
    booked: ExpertChatMessage
    consultation: ExpertConsultation | None = None

    @property
    def saved(self) -> list[ExpertChatMessage]:
        return [self.slots, self.booked]


@dataclass
class PickConflict:
    """A taken time: the old proposal (marked expired) and the fresh one, to
    publish before the router answers 409 `slot_taken`."""
    saved: list[ExpertChatMessage]


PickOutcome = PickBooked | PickConflict


def intro_text(minutes: int) -> str:
    # Signed in the expert's name (like the twin), so it speaks as the expert.
    return f"Great — let me find a time for our {minutes}-minute consultation."


def booked_text(label: str) -> str:
    return f"Consultation booked: {label} (simulated — nothing is charged)."


def no_free_times_text() -> str:
    return "I have no free times in the next two weeks. Write here and I'll get back to you."


def slot_label(moment: datetime) -> str:
    """"Tue 12 Dec, 4:00 PM" (English, whatever the server's locale)."""
    hour = moment.hour % 12 or 12
    return (f"{_WEEKDAYS[moment.weekday()]} {moment.day} {_MONTHS[moment.month - 1]}, "
            f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}")


def resolve_zone(user_zone: str | None, expert_zone: str | None) -> str:
    """The user's zone if we have a valid one, else the expert's, else UTC."""
    for candidate in (user_zone, expert_zone):
        if candidate and valid_timezone(candidate):
            return candidate
    return FALLBACK_ZONE


def hours_zone(expert_zone: str | None, market: str | None, user_zone: str | None) -> str:
    """The zone of the fixed times (10:00, 15:00, 17:00) offered when the expert
    has no availability: the expert's own, else their market's, else the
    user's, else UTC. Never the user's first: with a user in India and an
    expert in the US, the user's 2:30 PM is the expert's 4:00 AM."""
    for candidate in (expert_zone, MARKET_ZONES.get(market or ""), user_zone):
        if candidate and valid_timezone(candidate):
            return candidate
    return FALLBACK_ZONE


def next_slots(now: datetime, zone_name: str, display_zone: str | None = None) -> list[dict[str, str]]:
    """The three options: the next three business days after today (Monday
    to Friday, in `zone_name`, the expert's hours zone), at 10:00, 15:00 and
    17:00 respectively; labelled in `display_zone` (the user's) when given."""
    zone = ZoneInfo(zone_name)
    label_zone = ZoneInfo(display_zone) if display_zone else zone
    day = now.astimezone(zone).date()
    options: list[dict[str, str]] = []
    for slot_time in SLOT_TIMES:
        day += timedelta(days=1)
        while day.weekday() >= 5:  # noqa: PLR2004 - Saturday and Sunday
            day += timedelta(days=1)
        moment = datetime.combine(day, slot_time, tzinfo=zone)
        options.append({"id": f"slot-{len(options) + 1}", "starts_at": moment.isoformat(),
                        "label": slot_label(moment.astimezone(label_zone))})
    return options


def _options(starts: list[datetime], zone_name: str) -> list[dict[str, str]]:
    """The slots payload from UTC starts, labelled in the display zone."""
    zone = ZoneInfo(zone_name)
    return [
        {"id": f"slot-{index + 1}", "starts_at": start.isoformat(), "label": slot_label(start.astimezone(zone))}
        for index, start in enumerate(starts)
    ]


def _slots_availability(row: ExpertAvailability) -> Availability:
    return Availability(
        weekdays=row.weekdays, start_minute=row.start_minute, end_minute=row.end_minute,
        max_per_day=row.max_per_day, min_notice_minutes=row.min_notice_minutes, timezone=row.timezone,
    )


async def _busy_intervals(session: AsyncSession, expert_id: uuid.UUID, now: datetime) -> list[Interval]:
    """Booked consultations in the window, plus a day back so today's earlier
    ones still count against `max_per_day`."""
    horizon_end = now + timedelta(days=HORIZON_DAYS)
    rows = (await session.execute(
        select(ExpertConsultation).where(
            ExpertConsultation.expert_id == expert_id,
            ExpertConsultation.status == "booked",
            ExpertConsultation.starts_at < horizon_end,
            ExpertConsultation.ends_at > now - timedelta(days=1),
        )
    )).scalars().all()
    return [Interval(row.starts_at, row.ends_at) for row in rows]


async def _time_off(session: AsyncSession, expert_id: uuid.UUID, zone_name: str, now: datetime) -> list[DateRange]:
    first_day = now.astimezone(ZoneInfo(zone_name)).date()
    rows = (await session.execute(
        select(ExpertTimeOff).where(
            ExpertTimeOff.expert_id == expert_id,
            ExpertTimeOff.ends_on >= first_day,
            ExpertTimeOff.starts_on <= first_day + timedelta(days=HORIZON_DAYS),
        )
    )).scalars().all()
    return [DateRange(row.starts_on, row.ends_on) for row in rows]


async def _free_slots(  # noqa: PLR0913 - the booking's context, passed by name
                      session: AsyncSession, expert_id: uuid.UUID, duration_minutes: int,
                      now: datetime, want: int = 3, google_busy: list[Interval] | None = None) -> list[datetime]:
    availability = await session.get(ExpertAvailability, expert_id)
    if availability is None:
        return []
    booked = await _busy_intervals(session, expert_id, now)
    time_off = await _time_off(session, expert_id, availability.timezone, now)
    return free_slots(
        availability=_slots_availability(availability), time_off=time_off,
        busy=[*booked, *(google_busy or [])], booked=booked,
        duration_minutes=duration_minutes, now=now, horizon_days=HORIZON_DAYS, want=want,
    )


async def _expert_zone_and_market(session: AsyncSession, chat: ExpertChat) -> tuple[str | None, str | None]:
    """The expert's own zone (their user's timezone) and their market."""
    row = (await session.execute(
        select(User.timezone, Expert.market).join(Expert, Expert.user_id == User.id).where(Expert.id == chat.expert_id)
    )).first()
    return (row[0], row[1]) if row is not None else (None, None)


def _fixed_starts(now: datetime, zone_name: str, duration_minutes: int, busy: list[Interval],
                  want: int = 3) -> list[datetime]:
    """Without availability: the fixed business-day times, skipping what is taken."""
    zone = ZoneInfo(zone_name)
    busy_utc = [(item.starts_at.astimezone(UTC), item.ends_at.astimezone(UTC)) for item in busy]
    starts: list[datetime] = []
    day = now.astimezone(zone).date()
    for _ in range(HORIZON_DAYS):
        day += timedelta(days=1)
        while day.weekday() >= 5:  # noqa: PLR2004 - Saturday and Sunday
            day += timedelta(days=1)
        for slot_time in SLOT_TIMES:
            start = datetime.combine(day, slot_time, tzinfo=zone).astimezone(UTC)
            end = start + timedelta(minutes=duration_minutes)
            if any(start < busy_end and busy_start < end for busy_start, busy_end in busy_utc):
                continue
            starts.append(start)
            if len(starts) >= want:
                return starts
    return starts


async def _renewal(  # noqa: PLR0913 - one call site; the names are the context it needs
        session: AsyncSession, chat: ExpertChat, duration_minutes: int, display_zone: str,
        now: datetime, google_busy: list[Interval] | None = None, fixed_zone: str | None = None,
) -> tuple[list[dict[str, str]], str | None]:
    """A fresh proposal after a taken time: the next free times, or the
    no-free-times text when there is nothing left."""
    availability = await session.get(ExpertAvailability, chat.expert_id)
    if availability is not None:
        starts = await _free_slots(session, chat.expert_id, duration_minutes, now, google_busy=google_busy)
        if starts:
            return _options(starts, display_zone), None
        return [], no_free_times_text()
    busy = await _busy_intervals(session, chat.expert_id, now)
    starts = _fixed_starts(now, fixed_zone or display_zone, duration_minutes, [*busy, *(google_busy or [])])
    if starts:
        return _options(starts, display_zone), None
    return [], no_free_times_text()


def _parse_start(option: dict[str, object]) -> datetime:
    raw = option.get("starts_at")
    if not isinstance(raw, str):
        fail(422, "validation", field="option_id")
    try:
        start = datetime.fromisoformat(raw)
    except ValueError:
        fail(422, "validation", field="option_id")
    if start.tzinfo is None:
        fail(422, "validation", field="option_id")
    return start.astimezone(UTC)


async def _conflict(  # noqa: PLR0913 - one call site; the names are the context it needs
        session: AsyncSession, chat: ExpertChat, starts_at: datetime, ends_at: datetime,
        duration_minutes: int, now: datetime, google_busy: list[Interval] | None = None,
) -> bool:
    """Is the time still bookable? Overlap with a live consultation or the
    last Google read, past start, or outside the availability (weekday,
    range, notice, day off, cap)."""
    if starts_at <= now:
        return True
    overlap = (await session.execute(
        select(ExpertConsultation.id).where(
            ExpertConsultation.expert_id == chat.expert_id,
            ExpertConsultation.status == "booked",
            ExpertConsultation.starts_at < ends_at,
            ExpertConsultation.ends_at > starts_at,
        ).limit(1)
    )).first()
    if overlap is not None:
        return True
    if any(starts_at < item.ends_at and item.starts_at < ends_at for item in google_busy or []):
        return True
    availability = await session.get(ExpertAvailability, chat.expert_id)
    if availability is None:
        return False
    try:
        zone = ZoneInfo(availability.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return True
    local_start = starts_at.astimezone(zone)
    start_minutes = local_start.hour * 60 + local_start.minute
    if not availability.weekdays & (1 << local_start.weekday()):
        return True
    if start_minutes < availability.start_minute or start_minutes + duration_minutes > availability.end_minute:
        return True
    if starts_at < now + timedelta(minutes=availability.min_notice_minutes):
        return True
    time_off = await _time_off(session, chat.expert_id, availability.timezone, now)
    if any(item.starts_on <= local_start.date() <= item.ends_on for item in time_off):
        return True
    busy = await _busy_intervals(session, chat.expert_id, now)
    booked_today = sum(1 for item in busy if item.starts_at.astimezone(zone).date() == local_start.date())
    return booked_today >= availability.max_per_day


async def start(session: AsyncSession, access: ChatAccess, duration_minutes: int) -> ExpertChatMessage:
    """Validate the duration (it must be one of the expert's consultations)
    and save Wi's pending bubble. `access` comes from load_chat_for(lock=True)."""
    chat = access.chat
    offered = (await session.execute(
        select(ExpertOffering.id).where(ExpertOffering.expert_id == chat.expert_id,
                                        ExpertOffering.duration_minutes == duration_minutes)
    )).scalar_one_or_none()
    if offered is None:
        fail(422, "invalid_offering", field="duration_minutes")
    pending = actions.new_message(chat.id, sender="system", kind="text", body="", status="pending")
    await actions.save_messages(session, [pending])
    await session.flush()
    return pending


def schedule_finish(chat_id: uuid.UUID, message_id: uuid.UUID, duration_minutes: int) -> None:
    twin.spawn(partial(finish, chat_id, message_id, duration_minutes), chat_id)


async def finish(chat_id: uuid.UUID, message_id: uuid.UUID, duration_minutes: int) -> None:  # noqa: C901, PLR0915
    """After the delay: the bubble gets its fixed text and the slots message
    comes right after. Nothing if the bubble is gone or was already marked
    failed as stale."""
    await asyncio.sleep(CONSULTATION_DELAY_SECONDS)
    now = datetime.now(UTC)
    calendar_enabled = get_settings().app.expert_calendar_enabled
    google_busy: list[Interval] = []
    google_connected = False
    if calendar_enabled:
        # Google is read before the chat's FOR UPDATE: never I/O with the lock taken.
        async with db_manager.session() as pre_session:
            expert_id = (await pre_session.execute(
                select(ExpertChat.expert_id).where(ExpertChat.id == chat_id)
            )).scalar_one_or_none()
        if expert_id is not None:
            async with db_manager.session() as pre_session:
                prefetched = await google.prefetch_busy(pre_session, expert_id, now)
            google_busy, google_connected = prefetched.intervals, prefetched.connected
    async with db_manager.session() as session:
        chat = (await session.execute(
            select(ExpertChat).where(ExpertChat.id == chat_id).with_for_update().execution_options(populate_existing=True)
        )).scalar_one_or_none()
        message = await session.get(ExpertChatMessage, message_id, with_for_update=True, populate_existing=True)
        if chat is None or message is None or message.status != "pending":
            return
        if calendar_enabled and expert_id is not None:
            # Revalidate with what the prefetch left in the cache; no Google call under the lock.
            revalidated = await google.prefetch_busy(session, chat.expert_id, now, cache_only=True)
            google_busy = revalidated.intervals
        user_zone = (await session.execute(select(User.timezone).where(User.id == chat.user_id))).scalar_one_or_none()
        expert_zone, market = await _expert_zone_and_market(session, chat)
        zone = resolve_zone(user_zone, expert_zone)
        fixed_zone = hours_zone(expert_zone, market, user_zone)
        options: list[dict[str, str]] | None = None
        no_free: str | None = None
        if calendar_enabled:
            availability = await session.get(ExpertAvailability, chat.expert_id)
            if availability is not None:
                starts = await _free_slots(session, chat.expert_id, duration_minutes, now, google_busy=google_busy)
                if starts:
                    options = _options(starts, zone)
                else:
                    no_free = no_free_times_text()
            elif google_connected:
                # No availability but Google: skip its busy times and keep looking.
                booked = await _busy_intervals(session, chat.expert_id, now)
                starts = _fixed_starts(now, fixed_zone, duration_minutes, [*booked, *google_busy])
                if starts:
                    options = _options(starts, zone)
                else:
                    no_free = no_free_times_text()

        # The bubble "arrives" now (as the twin's replies do): its time is when it was finished.
        message.status = "done"
        message.body = no_free or intro_text(duration_minutes)
        message.created_at = func.clock_timestamp()
        await session.flush()
        await session.refresh(message, ["created_at"])
        if no_free is not None:
            # Nothing to offer: this bubble is the whole answer, and the chat's last message.
            chat.last_message_at = max(chat.last_message_at, message.created_at)
            await session.flush()
            await session.refresh(chat)
            saved = [message]
        else:
            if options is None:
                options = next_slots(now, fixed_zone, zone)
            slots = actions.new_message(
                chat.id, sender="system", kind="slots", body=SLOTS_BODY,
                meta={"duration": duration_minutes, "timezone": zone, "options": options, "picked": None},
            )
            await actions.save_messages(session, [slots])
            chat.last_message_at = max(chat.last_message_at, slots.created_at)
            await session.flush()
            await session.refresh(chat)
            saved = [message, slots]
    await hooks.notify_saved(chat, saved)


async def pick(  # noqa: C901, PLR0915 - one booking transaction, kept in one readable place
        session: AsyncSession, access: ChatAccess, message_id: uuid.UUID, option_id: str,
) -> PickOutcome:
    """The user taps a time. With the calendar flag, revalidate under the
    expert's lock and save the consultation; a taken time comes back as
    `PickConflict` with a fresh proposal (the router turns it into a 409
    `slot_taken` after the commit). 404 `message_not_found`, 409
    `already_picked`, 422 `validation` (unknown option). `access` comes from
    load_chat_for(lock=True), so two taps never both win."""
    chat = access.chat
    now = datetime.now(UTC)
    calendar_enabled = get_settings().app.expert_calendar_enabled
    google_busy: list[Interval] = []
    if calendar_enabled:
        # Prefetch before any lock: Google never runs with one taken.
        google_busy = (await google.prefetch_busy(session, chat.expert_id, now)).intervals
    message = (await session.execute(
        select(ExpertChatMessage).where(ExpertChatMessage.id == message_id, ExpertChatMessage.chat_id == chat.id,
                                        ExpertChatMessage.kind == "slots")
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if message is None:
        fail(404, "message_not_found")
    meta = dict(message.meta or {})
    if meta.get("picked") is not None:
        fail(409, "already_picked")
    option = next((o for o in meta.get("options", []) if o["id"] == option_id), None)
    if option is None:
        fail(422, "validation", field="option_id")
    duration = meta.get("duration")
    if not isinstance(duration, int) or isinstance(duration, bool) or duration <= 0:
        fail(422, "validation", field="duration")
    starts_at = _parse_start(option)
    ends_at = starts_at + timedelta(minutes=duration)

    if calendar_enabled:
        # The expert's lock serializes bookings across different chats; the
        # unique partial index is the second barrier.
        await session.execute(select(Expert.id).where(Expert.id == chat.expert_id).with_for_update())
        # Revalidate with the cache the prefetch filled; no Google call under the lock.
        google_busy = (await google.prefetch_busy(session, chat.expert_id, now, cache_only=True)).intervals
        if await _conflict(session, chat, starts_at, ends_at, duration, now, google_busy=google_busy):
            user_zone = (await session.execute(select(User.timezone).where(User.id == chat.user_id))).scalar_one_or_none()
            expert_zone, market = await _expert_zone_and_market(session, chat)
            display_zone = meta.get("timezone")
            if not isinstance(display_zone, str) or not valid_timezone(display_zone):
                display_zone = resolve_zone(user_zone, expert_zone)
            message.meta = {**meta, "picked": None, "expired": True}
            options, no_free = await _renewal(
                session, chat, duration, display_zone, now, google_busy=google_busy,
                fixed_zone=hours_zone(expert_zone, market, user_zone),
            )
            if no_free is not None:
                renewal = actions.new_message(chat.id, sender="system", kind="text", body=no_free)
            else:
                renewal = actions.new_message(
                    chat.id, sender="system", kind="slots", body=SLOT_TAKEN_BODY,
                    meta={"duration": duration, "timezone": display_zone, "options": options, "picked": None},
                )
            await actions.save_messages(session, [renewal])
            chat.last_message_at = max(chat.last_message_at, renewal.created_at)
            await session.flush()
            return PickConflict(saved=[message, renewal])

        offering = (await session.execute(
            select(ExpertOffering).where(ExpertOffering.expert_id == chat.expert_id,
                                         ExpertOffering.duration_minutes == duration)
        )).scalar_one_or_none()
        if offering is None:
            fail(422, "invalid_offering", field="duration_minutes")

    message.meta = {**meta, "picked": option_id}
    chat.booked_simulated_at = now
    line_meta: dict[str, object] = {
        "event": "booked", "option_id": option_id, "starts_at": option["starts_at"],
        "duration": duration, "simulated": True,
    }
    if calendar_enabled:
        consultation = ExpertConsultation(
            expert_id=chat.expert_id, user_id=chat.user_id, chat_id=chat.id,
            starts_at=starts_at, ends_at=ends_at, duration_minutes=duration,
            price_minor=offering.price_minor, currency=offering.currency,  # type: ignore[union-attr]
            status="booked", simulated=True, slots_message_id=message.id, option_id=option_id,
        )
        session.add(consultation)
        await session.flush()
        line_meta["consultation_id"] = str(consultation.id)
    line = actions.new_message(
        chat.id, sender="system", kind="system", body=booked_text(str(option["label"])), meta=line_meta,
    )
    await actions.save_messages(session, [line])
    actions.touch(chat, [line])   # the booking is news: the chat moves up and shows it as its last message
    await session.flush()
    return PickBooked(slots=message, booked=line, consultation=consultation if calendar_enabled else None)
