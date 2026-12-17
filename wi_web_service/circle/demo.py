"""Resolves which user_id Circle Intelligence should actually query for a
given signed-in user - almost always their own, except a demo-eligible
account, which shares one demo template account's real Expertise* data
instead of having its own empty network. This is a shared VIEW, not a
private per-demo-user copy the way wi_connectors's sample-episode seeding
gives each demo user their own private graph - deliberately simpler for
now, since building/maintaining a private copy of a 2000-person network
per demo signup is a heavier problem than Circle Intelligence needs
solved today (see config's circle_demo_template_user_id comment).

"Demo-eligible" is checked two ways, independently - either is enough:
a cloned demo GoogleConnection (wi_common.db.models.GoogleConnection.
is_demo, set by api/workspace.py's _clone_demo_connection, automatically
at login for demo.getwi.app or main.py's /auth/otp/verify), OR the
account's phone being on config.AppConfig.demo_phone_allowlist directly.
The second check exists because the first one DELIBERATELY never fires
for an account that already has its own real, non-demo Google connection
(see _clone_demo_connection's own docstring) - confirmed live (2026-11-02):
a real, already-connected beta.getwi.app account added to the allowlist
correctly kept its real Google connection untouched, but that also meant
it never got redirected to the demo template data at all. Circle
visibility and "which Google account is connected" are two different
questions; this function answers only the first one.
"""
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import User
from wi_common.utils.demo import is_demo_connection
from wi_web_service.config import get_settings


async def resolve_circle_user_id(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID:
    template_id = get_settings().app.circle_demo_template_user_id
    if not template_id:
        return user_id

    if await is_demo_connection(session, user_id):
        return uuid.UUID(template_id)

    user = await session.get(User, user_id)
    if user is not None and get_settings().app.is_demo_phone(user.phone_number):
        return uuid.UUID(template_id)

    return user_id
