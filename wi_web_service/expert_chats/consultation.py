"""The simulated one-to-one consultation. Nothing real happens: no
calendar is read and nothing is charged.

    start()    the user picked one of the expert's consultations: Wi's
               pending bubble is saved inside the request (the spinner)
    finish()   about a second later, in the background: the bubble becomes a
               FIXED text (no model) and a `slots` message follows with three
               invented times
    pick()     the user taps a time: the option is marked, the chat's
               `booked_simulated_at` is set and a `booked` system line is written

These messages are Wi's, not the twin's (`sender="system"` with kind `text` /
`slots`; the app signs them "Wi"): booking is a function of the app, not an
answer, so it never counts as a twin turn, works with the twin paused or
finished, and never shows "AI twin" right after "{Name} paused the AI twin"
(Martin, 2026-12-07). The times are the next three business days at
10:00, 15:00 and 17:00 in the user's time zone (else the expert's, else UTC).
Callers own the session and run `hooks.notify_saved` after the commit. Never
log message text.
"""
import asyncio
import logging
import uuid
from datetime import UTC, datetime, time, timedelta
from functools import partial
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertChat, ExpertChatMessage, ExpertOffering, User
from wi_common.db.session import db_manager
from wi_common.utils.timezones import valid_timezone
from wi_web_service.expert_onboarding.router import fail

from . import actions, hooks, twin
from .access import ChatAccess

logger = logging.getLogger("wi_web_service.expert_chats.consultation")

CONSULTATION_DELAY_SECONDS = 1.0
# One invented option per business day: the first day at 10:00, the second at 15:00, the third at 17:00.
SLOT_TIMES = (time(10, 0), time(15, 0), time(17, 0))
FALLBACK_ZONE = "UTC"
SLOTS_BODY = "Pick the time that suits you best."
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def intro_text(minutes: int, first_name: str) -> str:
    return f"Great — let me find a time for a {minutes}-minute consultation with {first_name}."


def booked_text(label: str) -> str:
    return f"Consultation booked: {label} (simulated — nothing is charged)."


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


def next_slots(now: datetime, zone_name: str) -> list[dict[str, str]]:
    """The three options: the next three business days after today (Monday
    to Friday, in `zone_name`), at 10:00, 15:00 and 17:00 respectively."""
    zone = ZoneInfo(zone_name)
    day = now.astimezone(zone).date()
    options: list[dict[str, str]] = []
    for slot_time in SLOT_TIMES:
        day += timedelta(days=1)
        while day.weekday() >= 5:  # noqa: PLR2004 - Saturday and Sunday
            day += timedelta(days=1)
        moment = datetime.combine(day, slot_time, tzinfo=zone)
        options.append({"id": f"slot-{len(options) + 1}", "starts_at": moment.isoformat(), "label": slot_label(moment)})
    return options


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


async def finish(chat_id: uuid.UUID, message_id: uuid.UUID, duration_minutes: int) -> None:
    """After the delay: the bubble gets its fixed text and the slots message
    comes right after. Nothing if the bubble is gone or was already marked
    failed as stale."""
    await asyncio.sleep(CONSULTATION_DELAY_SECONDS)
    async with db_manager.session() as session:
        chat = (await session.execute(
            select(ExpertChat).where(ExpertChat.id == chat_id).with_for_update().execution_options(populate_existing=True)
        )).scalar_one_or_none()
        message = await session.get(ExpertChatMessage, message_id, with_for_update=True, populate_existing=True)
        if chat is None or message is None or message.status != "pending":
            return
        first_name = await actions.expert_first_name(session, chat.expert_id)
        user_zone = (await session.execute(select(User.timezone).where(User.id == chat.user_id))).scalar_one_or_none()
        expert_zone = (await session.execute(
            select(User.timezone).join(Expert, Expert.user_id == User.id).where(Expert.id == chat.expert_id)
        )).scalar_one_or_none()
        zone = resolve_zone(user_zone, expert_zone)
        # The bubble "arrives" now (as the twin's replies do): its time is when it was finished.
        message.status, message.body = "done", intro_text(duration_minutes, first_name)
        message.created_at = func.clock_timestamp()
        await session.flush()
        await session.refresh(message, ["created_at"])
        slots = actions.new_message(
            chat.id, sender="system", kind="slots", body=SLOTS_BODY,
            meta={"duration": duration_minutes, "timezone": zone,
                  "options": next_slots(datetime.now(UTC), zone), "picked": None},
        )
        await actions.save_messages(session, [slots])
        chat.last_message_at = max(chat.last_message_at, slots.created_at)
        await session.flush()
        await session.refresh(chat)
    await hooks.notify_saved(chat, [message, slots])


async def pick(session: AsyncSession, access: ChatAccess, message_id: uuid.UUID, option_id: str,
               ) -> tuple[ExpertChatMessage, ExpertChatMessage]:
    """The user taps a time: returns the slots message (now with `picked`) and
    the `booked` system line. 404 `message_not_found`, 409 `already_picked`,
    422 `validation` (unknown option). `access` comes from load_chat_for(lock=True),
    so two taps never both win."""
    chat = access.chat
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
    message.meta = {**meta, "picked": option_id}
    chat.booked_simulated_at = datetime.now(UTC)
    line = actions.new_message(
        chat.id, sender="system", kind="system", body=booked_text(option["label"]),
        meta={"event": "booked", "option_id": option_id, "starts_at": option["starts_at"],
              "duration": meta.get("duration"), "simulated": True},
    )
    await actions.save_messages(session, [line])
    actions.touch(chat, [line])   # the booking is news: the chat moves up and shows it as its last message
    await session.flush()
    return message, line
