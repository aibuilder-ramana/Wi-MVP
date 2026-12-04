"""The user's location: area, city and country, stored on users
(location_area / _city / _country). Never a street, house or flat number:
the owner chose area + city (2026-11-28) for data minimisation, and
clean() strips anything that looks like one before it is saved.

Set only by the set_location tool, which the agent calls when the user says
where they live or answers Wi's question about it (agent/clarify_first/router.py's
note tells it to). Read once per message (graph.ainvoke_agent) so the agent,
the readiness check and research all know it. Only the area and city ever
go into a web search.
"""
import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_super_root.agent.llm import fast_client

logger = logging.getLogger("wi_super_root.agent.location")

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
