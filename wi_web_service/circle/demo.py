"""Resolves which user_id Circle Intelligence should actually query for a
given signed-in user - almost always their own, except a demo-flagged
account (see wi_data_access.models.GoogleConnection.is_demo), which shares
one demo template account's real Expertise* data instead of having its own
empty network. This is a shared VIEW, not a private per-demo-user copy the
way wi_ingestion's sample-episode seeding gives each demo user their own
private graph - deliberately simpler for now, since building/maintaining a
private copy of a 2000-person network per demo signup is a heavier problem
than Circle Intelligence needs solved today (see config's
circle_demo_template_user_id comment).
"""
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from demo.wi_data_access_demo.utils.demo import is_demo_connection

from ..config import get_settings


async def resolve_circle_user_id(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID:
    template_id = get_settings().app.circle_demo_template_user_id
    if not template_id:
        return user_id
    is_demo = await is_demo_connection(session, user_id)
    return uuid.UUID(template_id) if is_demo else user_id
