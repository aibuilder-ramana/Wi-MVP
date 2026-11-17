"""The user's time zone, best source first:

    1. what the user told Wi ("I'm in London now") - users.preferences
    2. their Google Calendar's own time zone (read live, cached a few hours)
    3. their phone's country code, when that country has a single zone
    4. unknown - the agent asks which city they're in before booking a time

Used once per message (graph.ainvoke_agent) so the agent reads "4pm" and
"tomorrow" in the user's own time, and by find_free_slots.
"""
import asyncio
import logging
import time
import uuid
from typing import Dict, Optional, Tuple

from sqlalchemy import select
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_nudges.time_rules import phone_timezone, valid_timezone

from ._google_connection import authed_service

logger = logging.getLogger("wi_super_root.timezone")

PREF_KEY = "timezone"
SOURCE_KEY = "timezone_source"
_CALENDAR_CACHE_SECONDS = 6 * 3600
_calendar_cache: Dict[uuid.UUID, Tuple[Optional[str], float]] = {}


def _e164(phone: Optional[str]) -> Optional[str]:
    digits = "".join(c for c in (phone or "") if c.isdigit())
    return f"+{digits}" if digits else None


async def stored_timezone(user_id: uuid.UUID) -> Optional[str]:
    async with db_manager.session() as session:
        prefs = (await session.execute(select(User.preferences).where(User.id == user_id))).scalar_one_or_none()
    zone = (prefs or {}).get(PREF_KEY)
    return zone if zone and valid_timezone(zone) else None


async def save_timezone(user_id: uuid.UUID, zone: str) -> None:
    async with db_manager.session() as session:
        user = (await session.execute(select(User).where(User.id == user_id))).scalar_one()
        # A new dict, so SQLAlchemy sees the JSONB change.
        user.preferences = {**(user.preferences or {}), PREF_KEY: zone, SOURCE_KEY: "user"}


async def calendar_timezone(user_id: uuid.UUID) -> Optional[str]:
    """The time zone set on the user's Google Calendar, or None (no Google
    connection, no calendar access, or the call failed). Every events.list
    answer carries it, which calendar.events allows."""
    cached = _calendar_cache.get(user_id)
    if cached and cached[1] > time.monotonic():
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


async def resolve_timezone(user_id: uuid.UUID, phone: Optional[str]) -> Tuple[Optional[str], str]:
    """(zone, source) - source is user | calendar | phone | unknown."""
    zone = await stored_timezone(user_id)
    if zone:
        return zone, "user"
    zone = await calendar_timezone(user_id)
    if zone:
        return zone, "calendar"
    zone = phone_timezone(_e164(phone))
    if zone:
        return zone, "phone"
    return None, "unknown"
