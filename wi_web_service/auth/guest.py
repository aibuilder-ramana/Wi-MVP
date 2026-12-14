"""Guests: the free messages a visitor gets before signing in with Google.

A visitor's first message on the chat (api/chat.py) creates a guest account:
a normal users row with no email or phone, marked preferences.guest, that the
whole agent runs on. The browser keeps it in its own cookie, wi_guest (a
signed JWT with audience "wi-guest"), never in wi_session: no page, API or
service that takes a signed-in user ever sees a guest (auth/session.py
refuses guest rows as well).

After GUEST_FREE_MESSAGES messages the chat answers sign_in_required. Signing
in with Google (auth/google_signin.py) then turns the guest into that account,
or, when the Google account already has one, folds the guest into it
(wi-super-root's /internal/accounts/merge). Guests nobody uses for 7 days are
deleted by wi-super-root's retention sweep (accounts.sweep_guests).

Abuse: one address may start GUEST_ACCOUNTS_PER_IP guests a day and
GUESTS_PER_DAY may start in all; the LLM daily budget caps the spend anyway.
"""
import logging
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Request, Response
from jwt import PyJWTError
from sqlalchemy import text

from wi_common.db.models import User, UserStatus
from wi_common.db.session import db_manager
from wi_common.security.session import JWT_ALGORITHM
from wi_common.utils.phone import generate_unique_invite_code

from ..config import get_settings
from . import rate_limit

logger = logging.getLogger("wi_web_service.auth.guest")

GUEST_COOKIE = "wi_guest"
GUEST_AUDIENCE = "wi-guest"
GUEST_COOKIE_DAYS = 7
DAY_SECONDS = 24 * 60 * 60


class GuestsFull(Exception):
    """No new guest now (this address or everyone reached today's limit)."""


def guests_on() -> bool:
    """Free guest messages are offered only while visitors can then sign in
    with Google (GOOGLE_SIGNIN_MODE) and some are allowed at all."""
    from .google_signin import signin_available  # noqa: PLC0415 - google_signin imports this module

    return signin_available() and get_settings().app.guest_free_messages > 0


def free_messages() -> int:
    """How many a visitor may send before signing in (0: none, sign in first)."""
    return get_settings().app.guest_free_messages if guests_on() else 0


def is_guest(user: User) -> bool:
    return bool((user.preferences or {}).get("guest"))


def messages_used(user: User) -> int:
    return int((user.preferences or {}).get("guest_messages") or 0)


def free_left(user: User) -> int:
    return max(get_settings().app.guest_free_messages - messages_used(user), 0)


def issue_guest_cookie(response: Response, user_id: uuid.UUID) -> None:
    settings = get_settings().session
    now = datetime.now(UTC)
    max_age = timedelta(days=GUEST_COOKIE_DAYS)
    token = jwt.encode({"sub": str(user_id), "aud": GUEST_AUDIENCE, "iat": now, "exp": now + max_age},
                       settings.secret_key, algorithm=JWT_ALGORITHM)
    response.set_cookie(GUEST_COOKIE, token, max_age=int(max_age.total_seconds()), httponly=True, secure=True,
                        samesite="lax", domain=settings.cookie_domain or None)


def clear_guest_cookie(response: Response) -> None:
    response.delete_cookie(GUEST_COOKIE, domain=get_settings().session.cookie_domain or None, secure=True,
                           httponly=True, samesite="lax")


async def guest_or_none(request: Request) -> User | None:
    """The guest account this browser holds, or None (no cookie, bad or
    expired token, or the account is gone or no longer a guest)."""
    token = request.cookies.get(GUEST_COOKIE)
    if not token:
        return None
    try:
        claims = jwt.decode(token, get_settings().session.secret_key, algorithms=[JWT_ALGORITHM],
                            audience=GUEST_AUDIENCE)
        user_id = uuid.UUID(str(claims["sub"]))
    except (PyJWTError, KeyError, ValueError):
        return None
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or user.status == UserStatus.DELETED or not is_guest(user):
        return None
    return user


async def start_guest(client_ip: str) -> User:
    """A new guest account, or GuestsFull."""
    settings = get_settings().app
    if not await rate_limit.check_and_increment(f"guest-ip:{client_ip}", settings.guest_accounts_per_ip, DAY_SECONDS):
        raise GuestsFull("this address")
    if not await rate_limit.check_and_increment("guest-all", settings.guests_per_day, DAY_SECONDS):
        raise GuestsFull("everyone")
    async with db_manager.session() as session:
        user = User(preferences={"guest": True, "guest_messages": 0},
                    invite_code=await generate_unique_invite_code(session))
        session.add(user)
        await session.commit()
        await session.refresh(user)
    logger.info("guest started", extra={"user_id": str(user.id)})
    return user


async def count_message(user: User) -> bool:
    """Counts one free message; False when none are left (nothing counted).
    One UPDATE, so two messages sent at once can't both take the last one."""
    async with db_manager.session() as session:
        result = await session.execute(_COUNT_MESSAGE, {"id": user.id, "limit": get_settings().app.guest_free_messages})
        await session.commit()
    return bool(result.rowcount)  # type: ignore[attr-defined]


_COUNT_MESSAGE = text("""
    UPDATE users
    SET preferences = preferences || jsonb_build_object(
            'guest_messages', COALESCE((preferences->>'guest_messages')::int, 0) + 1),
        updated_at = now()
    WHERE id = :id AND preferences ? 'guest'
      AND COALESCE((preferences->>'guest_messages')::int, 0) < :limit
""")
