"""Default hours (owner, 2026-12-20): an expert who never set their weekly
hours had no open times, so nobody could book them (13 of 15 live experts).
Like the default prices, every finished expert without hours gets Monday to
Friday, 9:00 to 17:00 in their own time zone, 2 hours' notice, bookable 14
days ahead; their Google Calendar's busy times still apply. The expert changes
them on the hours page. Never touches an expert who already has hours."""
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertAvailability, User
from wi_common.utils.timezones import valid_timezone

WORKDAY = [9 * 60, 17 * 60]
WINDOWS = [[WORKDAY]] * 5 + [[], []]          # Monday first
WEEKDAYS = 0b0011111                          # Monday to Friday
NOTICE_MINUTES = 120
HORIZON_DAYS = 14


def zone_for(user_zone: str | None, market: str | None) -> str:
    """The expert's own zone, else their market's, else UTC."""
    from ..expert_chats.consultation import MARKET_ZONES  # here: consultation imports the calendar jobs
    for candidate in (user_zone, MARKET_ZONES.get(market or "")):
        if candidate and valid_timezone(candidate):
            return candidate
    return "UTC"


def row_for(expert_id: uuid.UUID, zone: str) -> ExpertAvailability:
    return ExpertAvailability(
        expert_id=expert_id, windows=[[list(pair) for pair in day] for day in WINDOWS],
        weekdays=WEEKDAYS, start_minute=WORKDAY[0], end_minute=WORKDAY[1], max_per_day=None,
        min_notice_minutes=NOTICE_MINUTES, timezone=zone, gap_minutes=0, horizon_days=HORIZON_DAYS, paused=False,
    )


async def add_if_none(session: AsyncSession, expert: Expert) -> bool:
    """Adds the default hours when the expert has none. True if added."""
    if await session.get(ExpertAvailability, expert.id) is not None:
        return False
    user_zone = await session.scalar(select(User.timezone).where(User.id == expert.user_id))
    session.add(row_for(expert.id, zone_for(user_zone, expert.market)))
    return True
