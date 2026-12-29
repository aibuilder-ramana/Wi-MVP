"""The users table: who the user is - where they live (area and city),
their time zone, their name, their work (the headline of the LinkedIn
profile they shared). One file for the table, like the other memory files.

Set by the update_profile tool (agent/tools/user/profile_tool.py) when the
user says it; the time zone also comes from their Google Calendar and
their phone's country. Read once per message (graph.ainvoke_agent): the
agent's prompt, the clarify check (so Wi never asks for what it already
knows) and the research writer. Only the area and city ever go into a web
search - never the name, email, phone or employer.

Where they live - users.location_area / _city / _country: never a street,
house or flat number. The owner chose area + city (2026-11-28) for data
minimisation, and clean() strips anything that looks like one before it is
saved.

The time zone - users.timezone (wi_common.utils.timezones): set from the
phone's country code when the account is created, replaced by the Google
Calendar's zone once Google is connected, replaced by the user, with
user > calendar > phone - a weaker source never overwrites a stronger one.
Accounts made before this existed are filled in the first time they are
read. Used once per message so the agent reads "4pm" and "tomorrow" in the
user's own time, and by find_free_slots.
"""
import asyncio
import logging
import re
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select

from wi_common.db.models import User, UserProfileImport
from wi_common.db.session import db_manager
from wi_common.utils.timezones import e164, phone_timezone, valid_timezone

logger = logging.getLogger("wi_super_root.agent.memory.user_attributes")

MAX_NAME = 120


# --- where they live -------------------------------------------------------------------

MAX_PART = 80

# "#12", "B-12", "No. 4", "Flat 4B", "House 22", "Door 7/1", "Plot 9", "12th Cross",
# "4th Main", "100 Feet Road" - street-level detail, never stored. ("Sector
# 15" stays: in Noida or Gurgaon it is the area's name.)
_STREET_LEVEL = re.compile(
    r"(?i)(?:#\s*[\w/-]+|\b[a-z]{1,2}-\d+[\w/-]*"
    r"|\b(?:no\.?\s*\d[\w/-]*|(?:flat|house|door|plot|apt\.?|apartment|unit|villa)\s*(?:no\.?)?\s*\d[\w/-]*"
    r"|\d+(?:st|nd|rd|th)?\s+(?:cross|main|street|road|lane|block|floor)\b[^,]*"
    r"|\d+\s*(?:feet|ft)\s+road\b[^,]*))"
)
_PIN = re.compile(r"\b\d{5,6}\b")


@dataclass(frozen=True)
class Location:
    area: str | None
    city: str
    country: str | None

    @property
    def label(self) -> str:
        return ", ".join(p for p in (self.area, self.city, self.country) if p)


def clean(part: str | None) -> str | None:
    """One part, with street-level detail and PIN codes removed."""
    if not part:
        return None
    text = _PIN.sub("", _STREET_LEVEL.sub("", part))
    text = re.sub(r"\s*,\s*,+", ",", text)
    text = re.sub(r"\s+", " ", text).strip(" ,.-")
    return text[:MAX_PART] or None


def build(area: str | None, city: str | None, country: str | None) -> Location | None:
    city = clean(city)
    if not city:
        return None
    area = clean(area)
    if area and area.lower() == city.lower():
        area = None
    return Location(area, city, clean(country))


async def stored_location(user_id: uuid.UUID) -> Location | None:
    async with db_manager.session() as session:
        row = (await session.execute(
            select(User.location_area, User.location_city, User.location_country).where(User.id == user_id)
        )).first()
    if row is None or not row[1]:
        return None
    return Location(row[0], row[1], row[2])


async def save_location(user_id: uuid.UUID, location: Location) -> bool:
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        if user is None:
            return False
        user.location_area, user.location_city, user.location_country = location.area, location.city, location.country
        user.location_updated_at = func.now()
    return True


# --- their time zone -------------------------------------------------------------------

_CALENDAR_CACHE_SECONDS = 6 * 3600


async def authed_service(user_id: uuid.UUID, api: str, version: str) -> Any:
    """The Google client (agent/connections/google.py), imported here: the
    tools package imports this module, so a top-level import is a cycle."""
    from wi_super_root.agent.connections import google  # noqa: PLC0415
    return await google.authed_service(user_id, api, version)
_calendar_cache: dict[uuid.UUID, tuple[str | None, float]] = {}


async def _stored(user_id: uuid.UUID) -> tuple[str | None, str | None]:
    async with db_manager.session() as session:
        row = (await session.execute(
            select(User.timezone, User.timezone_source).where(User.id == user_id)
        )).first()
    if row and row[0] and valid_timezone(row[0]):
        return row[0], row[1] or "user"
    return None, None


async def stored_timezone(user_id: uuid.UUID) -> str | None:
    return (await _stored(user_id))[0]


async def save_timezone(user_id: uuid.UUID, zone: str, source: str = "user") -> bool:
    """Stores the zone unless a stronger source already set one. True if saved."""
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        return bool(user is not None and user.set_timezone(zone, source))


async def calendar_timezone(user_id: uuid.UUID, fresh: bool = False) -> str | None:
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


async def sync_calendar_timezone(user_id: uuid.UUID) -> str | None:
    """Right after Google is connected: take the calendar's zone, unless the
    user chose one themselves."""
    zone = await calendar_timezone(user_id, fresh=True)
    if zone and await save_timezone(user_id, zone, "calendar"):
        return zone
    return None


async def resolve_timezone(user_id: uuid.UUID, phone: str | None) -> tuple[str | None, str]:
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
        return zone, source or "user"
    from_phone = phone_timezone(e164(phone))
    if from_phone:
        await save_timezone(user_id, from_phone, "phone")
        return from_phone, "phone"
    return None, "unknown"


# --- their name ------------------------------------------------------------------------

async def save_name(user_id: uuid.UUID, name: str) -> str | None:
    """Their name as they gave it ("My name is Rajesh Kumar"); what to call
    them ("call me Raj") is a preference. Returns what was saved."""
    name = re.sub(r"\s+", " ", name).strip(" .,")[:MAX_NAME]
    if not name:
        return None
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        if user is None:
            return None
        user.name = name
    return name


# --- for the prompt ----------------------------------------------------------------------

@dataclass(frozen=True)
class Identity:
    location: Location | None = None
    timezone: str | None = None
    headline: str | None = None

    def text(self) -> str:
        """For prompts, one fact per line; "" when nothing is known."""
        lines = []
        if self.location:
            lines.append(f"Lives in: {self.location.label}")
        if self.timezone:
            lines.append(f"Time zone: {self.timezone}")
        if self.headline:
            lines.append(f"Work: {self.headline}")
        return "\n".join(lines)


async def load(user_id: uuid.UUID, tz_name: str | None) -> Identity:
    """Never raises: a failed read only means less context."""
    try:
        async with db_manager.session() as session:
            row = (await session.execute(
                select(User.location_area, User.location_city, User.location_country, User.linkedin_profile)
                .where(User.id == user_id)
            )).first()
    except Exception:
        logger.warning("could not read the user's profile", exc_info=True)
        return Identity(timezone=tz_name)
    if row is None:
        return Identity(timezone=tz_name)
    location = Location(row[0], row[1], row[2]) if row[1] else None
    headline = (row[3] or {}).get("headline") if isinstance(row[3], dict) else None
    return Identity(location, tz_name, str(headline)[:120] if headline else None)


# --- their background, for every question ------------------------------------------------
# Owner, 2026-12-29: "every question read your background - without it how will
# we define personalized answers". Until then only the LinkedIn headline was in
# every message; the rest of LinkedIn waited for a career question, and the
# "about me" they approved in Claude or ChatGPT for "what do you know about me".
# Read once per message into the agent's prompt and the helpers (clarify,
# criticality) - never into `profile`, which reaches the web-search model.
BACKGROUND_EXPERIENCE = 4         # most recent roles
BACKGROUND_SKILLS = 12
BACKGROUND_SUMMARY_CHARS = 400
BACKGROUND_IMPORT_CHARS = 800     # each approved "about me"
BACKGROUND_MAX_CHARS = 2000


def background_lines(linkedin: dict[str, Any] | None, imported: Sequence[str] = ()) -> list[str]:
    """Their work and education (LinkedIn), and what they approved about
    themselves in Claude or ChatGPT, as short lines - never their name."""
    data = linkedin if isinstance(linkedin, dict) else {}
    lines: list[str] = []
    for entry in (data.get("work_experience") or [])[:BACKGROUND_EXPERIENCE]:
        if isinstance(entry, dict) and (role := " at ".join(str(b) for b in (entry.get("title"), entry.get("company")) if b)):
            lines.append(f"Work experience: {role}" + (f" ({entry['dates']})" if entry.get("dates") else ""))
    for entry in (data.get("education") or [])[:2]:
        if isinstance(entry, dict) and (school := ", ".join(str(b) for b in (entry.get("degree"), entry.get("school")) if b)):
            lines.append(f"Education: {school}")
    if skills := [str(x) for x in (data.get("skills") or [])[:BACKGROUND_SKILLS] if x]:
        lines.append("Skills: " + ", ".join(skills))
    if summary := " ".join(str(data.get("summary") or "").split()):
        lines.append("LinkedIn summary: " + summary[:BACKGROUND_SUMMARY_CHARS])
    lines += ["About them (they approved it): " + t[:BACKGROUND_IMPORT_CHARS]
              for t in (" ".join(x.split()) for x in imported) if t]
    return _capped(lines)


def _capped(lines: list[str]) -> list[str]:
    kept, size = [], 0
    for line in lines:
        if size + len(line) > BACKGROUND_MAX_CHARS:
            break
        kept.append(line)
        size += len(line) + 1
    return kept


async def background(user_id: uuid.UUID) -> str:
    """Never raises: a failed read only means less context."""
    try:
        async with db_manager.session() as session:
            linkedin = (await session.execute(select(User.linkedin_profile).where(User.id == user_id))).scalar_one_or_none()
            imported = (await session.execute(
                select(UserProfileImport.summary).where(UserProfileImport.user_id == user_id)
                .order_by(UserProfileImport.updated_at.desc())
            )).scalars().all()
    except Exception:
        logger.warning("could not read the user's background", exc_info=True)
        return ""
    return "\n".join(background_lines(linkedin, [t for t in imported if t]))


def background_section(text: str) -> str:
    """For the agent's prompt."""
    return (f"\n\nTheir background (use it to fit every answer to them, and pass what matters in get_answer's "
            f"details):\n{text}") if text else ""


def prompt_section(identity_text: str | None) -> str:
    """For the agent's prompt. Asking where they live is the clarify step's
    job (agent/clarify/question.py), not the agent's."""
    if identity_text:
        return (f"\n\nAbout the user:\n{identity_text}\nUse this to fit every answer to them (their city for "
                "anything local, their work for career questions) unless they name something else.")
    return ("\n\nWhere the user lives is unknown: don't guess it. If they say their area and city, save it "
            "with update_profile.")
