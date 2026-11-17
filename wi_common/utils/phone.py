"""One shared way to normalize and match phone numbers, used by both
wi_web_service (collecting a number during onboarding) and wi_super_root
(matching an inbound WhatsApp number back to a user) - having two separate
implementations is exactly how they'd quietly drift out of sync with each
other.
"""
import re
import secrets
import uuid
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.utils.timezones import e164, phone_timezone, with_timezone
from wi_common.db.models import User, UserStatus

# National-significant-number length used for country-code-agnostic
# matching. 10 covers India, the US, and most other countries' subscriber
# numbers; revisit if Wi ever needs a country whose national number is a
# different length.
NATIONAL_NUMBER_LENGTH = 10


def normalize_phone_number(raw: str) -> str:
    """Clean a user-entered, Twilio-supplied, or Meta-webhook number into
    E.164: strip the "whatsapp:" wire-format prefix, collapse spaces/
    dashes/parens/an existing "+", then always prepend exactly one "+" to
    the remaining digits. Raises ValueError if nothing usable is left.

    Confirmed live (2026-10-26): Meta's real webhook from_number is
    always bare digits with no "+" at all (e.g. "918307952536", country
    code included) - this function previously only added "+" back when
    the input already had one, so it could never actually succeed for a
    real WhatsApp number, only for web-collected ones (whose input
    widget already includes "+"). find_user_by_phone's own lookup uses
    the more lenient national_number() match instead, which is why every
    WhatsApp message *lookup* worked fine all along - only *creation*
    (find_or_create_user_by_phone, first exercised for a real bare-digit
    number by WhatsApp-first onboarding) ever hit this path and failed.
    """
    phone = raw.strip()
    if phone.startswith("whatsapp:"):
        phone = phone[len("whatsapp:"):]
    digits = re.sub(r"\D", "", phone)
    if not digits:
        raise ValueError("phone_number must contain digits")
    phone = "+" + digits
    if len(digits) < NATIONAL_NUMBER_LENGTH:
        raise ValueError(f"phone_number must contain at least {NATIONAL_NUMBER_LENGTH} digits")
    return phone


def national_number(phone_number: str) -> str:
    """Strip everything but digits, then keep only the last
    NATIONAL_NUMBER_LENGTH - lets two numbers match even when one has a
    country code and the other doesn't, or either has formatting baked in
    (both happen in practice: Twilio always sends full E.164, but numbers
    typed into a form have shown up as e.g. "+91 83079-52536").
    """
    digits = re.sub(r"\D", "", phone_number)
    return digits[-NATIONAL_NUMBER_LENGTH:]


async def find_user_by_phone(session: AsyncSession, phone_number: str) -> Optional[User]:
    """Look up a user by phone number, tolerant of country code/formatting
    differences on either side (see national_number). Caller owns the
    session/transaction.
    """
    number = national_number(phone_number)
    if not number:
        return None

    # Normalize the stored column the same way at query time rather than
    # requiring stored numbers to already be clean E.164.
    normalized_column = func.regexp_replace(User.phone_number, r"\D", "", "g")
    result = await session.execute(
        select(User).where(normalized_column.like(f"%{number}"))
    )
    return result.scalars().first()


async def find_user_by_invite_code(session: AsyncSession, invite_code: str) -> Optional[User]:
    result = await session.execute(select(User).where(User.invite_code == invite_code))
    return result.scalars().first()


async def count_active_users(session: AsyncSession) -> int:
    """Everyone except soft-deleted accounts - what wi_web_service's invite
    cap (see auth/invites.py) measures itself against, so a deleted account
    frees its slot for someone else rather than counting forever.
    """
    result = await session.execute(
        select(func.count()).select_from(User).where(User.status != UserStatus.DELETED)
    )
    return result.scalar_one()


async def generate_unique_invite_code(session: AsyncSession) -> str:
    """Public so any code path that creates a User row (find_or_create_user_by_phone
    below, and oauth.py's rare "cookie pointed at a deleted row" fallback)
    can satisfy invite_code's NOT NULL/unique constraint the same way.
    8 hex chars - collision odds are negligible at this app's scale, but
    retry a few times against the DB's unique constraint rather than trust
    that blindly.
    """
    for _ in range(5):
        code = secrets.token_hex(4)
        if await find_user_by_invite_code(session, code) is None:
            return code
    raise RuntimeError("Could not generate a unique invite code")


async def find_or_create_user_by_phone(
    session: AsyncSession, raw_phone_number: str, invited_by_id: Optional[uuid.UUID] = None,
) -> User:
    """Onboarding's entry point: a phone number is the first thing collected,
    before Google is ever connected - so this may well be creating a User
    row with no email/name yet (see models/user.py, both now nullable).
    complete_connection() fills those in later once Google consent happens.

    invited_by_id is only consulted when actually creating a row - whether
    a brand-new phone number is even allowed to create one (invite cap,
    invite-code validity) is wi_web_service's call, not this function's;
    see auth/invites.py.resolve_inviter, which callers run first and pass
    the result straight through here.
    """
    phone = normalize_phone_number(raw_phone_number)
    user = await find_user_by_phone(session, phone)
    if user is not None:
        return user

    user = User(
        phone_number=phone,
        invite_code=await generate_unique_invite_code(session),
        invited_by_id=invited_by_id,
        # First guess at the time zone, from the country code; Google
        # Calendar or the user can replace it later (utils/timezones.py).
        preferences=with_timezone({}, phone_timezone(e164(phone)), "phone") or {},
    )
    session.add(user)
    await session.flush()
    return user
