"""A call booked with a Wi Expert (demo): the WhatsApp confirmation and a
reminder before the call.

wi-web-service's booking page records the (mock) payment, then calls
POST /internal/expert-booked (internal_api.py), which lands here. The
reminder is an ordinary wi_nudges reminder, so it fires, snoozes and
cancels like any other.
"""
import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from wi_common.db.models import ExpertRecommendation, User
from wi_common.db.session import db_manager
from wi_common.experts import Expert
from wi_common.experts.generated import for_record
from wi_common.utils.timezones import valid_timezone
from wi_nudges import presentation
from wi_nudges import service as nudges_service
from wi_super_root.agent.memory.user_attributes import resolve_timezone
from wi_super_root.whatsapp.send import send_text_message

logger = logging.getLogger("wi_super_root.demo.expert_booking")

REMIND_BEFORE = timedelta(minutes=15)
SOURCE = "expert_booking"


@dataclass(frozen=True)
class Booked:
    sent: bool
    reminder: bool
    when: str


class BookingNotFound(LookupError):
    pass


async def _zone(user: User, browser_tz: str | None) -> str:
    """The user's own zone; the browser's when Wi doesn't know it yet."""
    zone, _ = await resolve_timezone(user.id, user.phone_number)
    if zone:
        return zone
    return browser_tz if browser_tz and valid_timezone(browser_tz) else "UTC"


def confirmation_text(expert: Expert, when: str, reminder: bool) -> str:
    lines = [
        f"✅ You're booked with {expert.name} ({expert.title}).",
        f"📅 {when[0].upper() + when[1:]} · {expert.price_unit}",
        f"💳 {expert.price} paid (demo - nothing was charged)",
    ]
    if reminder:
        lines += ["", "I'll remind you here 15 minutes before the call."]
    return "\n".join(lines)


async def booked(token: str, slot_utc: datetime, browser_tz: str | None, now: datetime | None = None) -> Booked:
    now = now or datetime.now(UTC)
    async with db_manager.session() as session:
        rec = await session.get(ExpertRecommendation, token)
        user = await session.get(User, rec.user_id) if rec is not None else None
    found = for_record(rec) if rec is not None else None
    expert = found[0] if found is not None else None
    if rec is None or user is None or expert is None or rec.expires_at < now:
        raise BookingNotFound(token)

    zone = await _zone(user, browser_tz)
    when = presentation.format_when(slot_utc, zone, now)
    reminder = False
    if user.phone_number and nudges_service.nudges_enabled_for(user.phone_number):
        title = f"Call with {expert.name} ({expert.title})"
        reminder = await nudges_service.create_reminder_at(user.id, title, slot_utc - REMIND_BEFORE, zone, SOURCE, now)
    sent = False
    if user.phone_number:
        text = confirmation_text(expert, when, reminder)
        sent = await asyncio.to_thread(send_text_message, user.phone_number, text) is not None
    logger.info("expert call booked", extra={"user_id": str(user.id), "expert_id": expert.id,
                                             "reminder": reminder, "sent": sent})
    return Booked(sent=sent, reminder=reminder, when=when)

