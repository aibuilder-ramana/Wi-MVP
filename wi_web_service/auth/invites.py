"""Signup eligibility for a brand-new phone number: is there room under the
user cap, and do they have a valid invite (or are they one of the
hardcoded initial-cohort numbers)? A *returning* user (one find_user_by_phone
already finds) never goes through this - the cap and invite requirement
only ever gate account creation, not logging back in.
"""
import uuid
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from wi_data_access.utils.phone import count_active_users, find_user_by_invite_code

from ..config import get_settings
from .initial_users import INITIAL_USER_PHONE_NUMBERS


class SignupNotAllowed(Exception):
    """Raised when a new phone number can't create an account: the cap is
    full, or the invite code doesn't resolve and the number isn't on the
    hardcoded initial-cohort list.
    """


async def resolve_inviter(
    session: AsyncSession, phone_number: str, invite_code: Optional[str],
) -> Optional[uuid.UUID]:
    """phone_number must already be normalized E.164 (see
    wi_data_access.utils.phone.normalize_phone_number) - callers run this
    before find_or_create_user_by_phone and pass the result straight
    through as invited_by_id. Returns None for the initial cohort (no
    inviter to record); raises SignupNotAllowed otherwise if the number
    can't join.

    Read-only - safe to call twice for the same signup (once to validate at
    OTP-request time, again at verify time before actually creating the
    row), since invite codes are reusable rather than consumed.
    """
    if await count_active_users(session) >= get_settings().app.max_users:
        raise SignupNotAllowed("Wi is full right now - check back soon")

    if phone_number in INITIAL_USER_PHONE_NUMBERS:
        return None

    if not invite_code:
        raise SignupNotAllowed("You need an invite link to join Wi")

    inviter = await find_user_by_invite_code(session, invite_code)
    if inviter is None:
        raise SignupNotAllowed("This invite link isn't valid")
    return inviter.id
