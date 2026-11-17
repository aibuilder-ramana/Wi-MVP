"""The user's time zone - one stored value (wi_common.utils.timezones):

    set from the phone's country code when the account is created,
    replaced by the Google Calendar's zone once Google is connected,
    replaced by the user (website settings or WhatsApp set_timezone),
    with user > calendar > phone - a weaker source never overwrites a
    stronger one.

Accounts made before this existed are filled in the first time they are
read. Used once per message (graph.ainvoke_agent) so the agent reads
"4pm" and "tomorrow" in the user's own time, and by find_free_slots.
"""
import asyncio
import logging
import time
import uuid
from typing import Dict, Optional, Tuple

from sqlalchemy import select
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.utils.timezones import PREF_KEY, SOURCE_KEY, e164, phone_timezone, valid_timezone, with_timezone

from ._google_connection import authed_service

logger = logging.getLogger("wi_super_root.timezone")

_CALENDAR_CACHE_SECONDS = 6 * 3600
_calendar_cache: Dict[uuid.UUID, Tuple[Optional[str], float]] = {}


async def _stored(user_id: uuid.UUID) -> Tuple[Optional[str], Optional[str]]:
    async with db_manager.session() as session:
        prefs = (await session.execute(select(User.preferences).where(User.id == user_id))).scalar_one_or_none()
    zone = (prefs or {}).get(PREF_KEY)
    if zone and valid_timezone(zone):
        return zone, (prefs or {}).get(SOURCE_KEY) or "user"
    return None, None


async def stored_timezone(user_id: uuid.UUID) -> Optional[str]:
    return (await _stored(user_id))[0]


async def save_timezone(user_id: uuid.UUID, zone: str, source: str = "user") -> bool:
    """Stores the zone unless a stronger source already set one. True if saved."""
    async with db_manager.session() as session:
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is None:
            return False
        updated = with_timezone(user.preferences, zone, source)
        if updated is None:
            return False
        user.preferences = updated  # a new dict, so SQLAlchemy sees the change
    return True


async def calendar_timezone(user_id: uuid.UUID, fresh: bool = False) -> Optional[str]:
    """The time zone set on the user's Google Calendar, or None (no Google
    connection, no calendar access, or the call failed). Every events.list
    answer carries it, which calendar.events allows."""
    cached = _calendar_cache.get(user_id)
    if cached and cached[1] > time.monotonic() and not fresh:
        return cached[0]
    zone = None
    try:
        service, _ = await authed_service(user_id, "calendar", "v3")
        if service is not None:
            answer = await asyncio.to_thread(service.events().list(calendarId="primary", maxResults=1).execute)
            candidate = answer.get("timeZone")
            zone = candidate if candidate and valid_timezone(candidate) else None
    except Exception:
        logger.warning("calendar time zone lookup failed user_id=%s", user_id, exc_info=True)
        return None  # not cached, so the next message tries again
    _calendar_cache[user_id] = (zone, time.monotonic() + _CALENDAR_CACHE_SECONDS)
    return zone


async def sync_calendar_timezone(user_id: uuid.UUID) -> Optional[str]:
    """Right after Google is connected: take the calendar's zone, unless the
    user chose one themselves."""
    zone = await calendar_timezone(user_id, fresh=True)
    if zone and await save_timezone(user_id, zone, "calendar"):
        return zone
    return None


async def resolve_timezone(user_id: uuid.UUID, phone: Optional[str]) -> Tuple[Optional[str], str]:
    """(zone, source) - source is user | calendar | phone | unknown."""
    zone, source = await _stored(user_id)
    if source == "user":
        return zone, source
    # Not chosen by the user: the calendar's zone, when there is one, wins
    # over the phone's (covers Google connected before this existed).
    calendar = await calendar_timezone(user_id)
    if calendar:
        if calendar != zone or source != "calendar":
            await save_timezone(user_id, calendar, "calendar")
        return calendar, "calendar"
    if zone:
        return zone, source
    from_phone = phone_timezone(e164(phone))
    if from_phone:
        await save_timezone(user_id, from_phone, "phone")
        return from_phone, "phone"
    return None, "unknown"
