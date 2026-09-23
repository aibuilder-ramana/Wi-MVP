"""Signup eligibility for a brand-new phone number: is there room under the
user cap, and - only if an invite code was actually given - does it
resolve to a real inviter? Open signup otherwise: no code at all is fine,
as long as the cap isn't full. A *returning* user (one find_user_by_phone
already finds) never goes through this - the cap and invite check only
ever gate account creation, not logging back in.
"""
import uuid
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from wi_data_access.utils.phone import count_active_users, find_user_by_invite_code

from ..config import get_settings


class SignupNotAllowed(Exception):
    """Raised when a new phone number can't create an account: the cap is
    full, or an invite code was given but doesn't resolve to anything.
    """


async def resolve_inviter(
    session: AsyncSession, phone_number: str, invite_code: Optional[str],
) -> Optional[uuid.UUID]:
    """phone_number must already be normalized E.164 (see
    wi_data_access.utils.phone.normalize_phone_number) - callers run this
    before find_or_create_user_by_phone and pass the result straight
    through as invited_by_id. Returns None for an invite-less signup (no
    inviter to record); raises SignupNotAllowed if the cap is full, or if
    a *given* invite code doesn't resolve to a real inviter - a typo'd or
    fabricated code is rejected outright rather than silently treated as
    no code, since that's more likely a genuine mistake worth surfacing
    than an anonymous signup in disguise.

    Read-only - safe to call twice for the same signup (once to validate at
    OTP-request time, again at verify time before actually creating the
    row), since invite codes are reusable rather than consumed.
    """
    if await count_active_users(session) >= get_settings().app.max_users:
        raise SignupNotAllowed("Wi is full right now - check back soon")

    if not invite_code:
        return None

    inviter = await find_user_by_invite_code(session, invite_code)
    if inviter is None:
        raise SignupNotAllowed("This invite link isn't valid")
    return inviter.id
