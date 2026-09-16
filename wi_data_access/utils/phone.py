"""One shared way to normalize and match phone numbers, used by both
wi_web_service (collecting a number during onboarding) and wi_super_root
(matching an inbound WhatsApp number back to a user) - having two separate
implementations is exactly how they'd quietly drift out of sync with each
other.
"""
import re
import uuid
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User

# National-significant-number length used for country-code-agnostic
# matching. 10 covers India, the US, and most other countries' subscriber
# numbers; revisit if Wi ever needs a country whose national number is a
# different length.
NATIONAL_NUMBER_LENGTH = 10


def normalize_phone_number(raw: str) -> str:
    """Clean a user-entered or Twilio-supplied number into E.164: strip the
    "whatsapp:" wire-format prefix, collapse spaces/dashes/parens, keep a
    leading "+" if present. Raises ValueError if nothing usable is left.
    """
    phone = raw.strip()
    if phone.startswith("whatsapp:"):
        phone = phone[len("whatsapp:"):]
    has_plus = phone.startswith("+")
    digits = re.sub(r"\D", "", phone)
    if not digits:
        raise ValueError("phone_number must contain digits")
    phone = ("+" + digits) if has_plus else digits
    if not phone.startswith("+"):
        raise ValueError("phone_number must be in E.164 format, e.g. +14155551234")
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


async def find_or_create_user_by_phone(session: AsyncSession, raw_phone_number: str) -> User:
    """Onboarding's entry point: a phone number is the first thing collected,
    before Google is ever connected - so this may well be creating a User
    row with no email/name yet (see models/user.py, both now nullable).
    complete_connection() fills those in later once Google consent happens.
    """
    phone = normalize_phone_number(raw_phone_number)
    user = await find_user_by_phone(session, phone)
    if user is not None:
        return user

    user = User(phone_number=phone)
    session.add(user)
    await session.flush()
    return user
