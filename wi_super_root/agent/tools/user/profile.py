"""What Wi knows about the user that should shape every answer, read once
per message (graph.ainvoke_agent): where they are, their time zone and
their professional headline (from the LinkedIn profile they shared).

It goes to the agent's prompt, the readiness check (so Wi never asks for
what it already knows) and the research writer. Only the area and city go
into web searches - never the name, email, phone or employer.
"""
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_super_root.agent.tools.user.location import Location

logger = logging.getLogger("wi_super_root.agent.profile")


@dataclass(frozen=True)
class UserProfile:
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


async def load(user_id: uuid.UUID, tz_name: str | None) -> UserProfile:
    """Never raises: a failed read only means less context."""
    try:
        async with db_manager.session() as session:
            row = (await session.execute(
                select(User.location_area, User.location_city, User.location_country, User.linkedin_profile)
                .where(User.id == user_id)
            )).first()
    except Exception:
        logger.warning("could not read the user's profile", exc_info=True)
        return UserProfile(timezone=tz_name)
    if row is None:
        return UserProfile(timezone=tz_name)
    location = Location(row[0], row[1], row[2]) if row[1] else None
    headline = (row[3] or {}).get("headline") if isinstance(row[3], dict) else None
    return UserProfile(location, tz_name, str(headline)[:120] if headline else None)
