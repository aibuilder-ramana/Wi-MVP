"""Default prices (owner, 2026-12-19): until experts set their own, every
finished expert is bookable at $100 an hour, or about the same in rupees in
India (a market takes only its own currency). The expert edits them later on
the prices page. Never touches an expert who already has a price."""
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertOffering

from . import rules

# Minor units per call length: cents or paise.
DEFAULTS = {
    "USD": {30: 5_000, 60: 10_000},       # $50 · $100
    "INR": {30: 425_000, 60: 850_000},    # ₹4,250 · ₹8,500
}


def offerings_for(expert_id: uuid.UUID, market: str) -> list[ExpertOffering]:
    currency = rules.CURRENCY[market]
    return [ExpertOffering(expert_id=expert_id, duration_minutes=minutes, price_minor=price, currency=currency)
            for minutes, price in DEFAULTS[currency].items()]


async def add_if_none(session: AsyncSession, expert: Expert) -> bool:
    """Adds the defaults when the expert has no price at all. True if added."""
    count = await session.scalar(
        select(func.count()).select_from(ExpertOffering).where(ExpertOffering.expert_id == expert.id))
    if count:
        return False
    session.add_all(offerings_for(expert.id, expert.market))
    return True
