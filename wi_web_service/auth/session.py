"""Signed session cookie: a JWT (PyJWT; python-jose was dropped 2026-11-12
for an unfixed vulnerability) rather than a hand-rolled signing scheme. Stateless by
design (no server-side session table) - the trade-off is that a session
can't be revoked early (e.g. before its 30-day expiry) without adding one;
acceptable for this account-settings surface, worth revisiting if that
changes.
"""
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request, Response
from jwt import PyJWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import User
from wi_common.db.session import db_manager

from ..config import get_settings

SESSION_COOKIE = "wi_session"
JWT_ALGORITHM = "HS256"


def issue_session_cookie(response: Response, user_id: uuid.UUID) -> None:
    settings = get_settings().session
    now = datetime.now(UTC)
    max_age = timedelta(days=settings.max_age_days)
    token = jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + max_age},
        settings.secret_key,
        algorithm=JWT_ALGORITHM,
    )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(max_age.total_seconds()),
        httponly=True,
        secure=True,
        samesite="lax",
        domain=settings.cookie_domain or None,
    )


def clear_session_cookie(response: Response) -> None:
    # Must match issue_session_cookie's domain= exactly - delete_cookie
    # with a different (or missing) Domain attribute doesn't clear the
    # real cookie, it just sets an unrelated second one, leaving the
    # original behind.
    settings = get_settings().session
    response.delete_cookie(SESSION_COOKIE, domain=settings.cookie_domain or None)


def _decode_user_id(token: str) -> uuid.UUID:
    settings = get_settings().session
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[JWT_ALGORITHM])
    except PyJWTError as error:
        raise HTTPException(status_code=401, detail="Invalid or expired session") from error
    subject = payload.get("sub")
    if not subject:
        raise HTTPException(status_code=401, detail="Invalid session")
    return uuid.UUID(subject)


async def signed_in_row(session: AsyncSession, user: User) -> User:
    """The signed-in user's row, re-read in this session for an update.
    Missing only if the account was deleted mid-request: treated as
    signed out."""
    db_user = await session.get(User, user.id)
    if db_user is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    return db_user


async def get_signed_in_user_or_none(request: Request) -> User | None:
    """Same lookup as get_current_user, but returns None instead of raising
    on any failure (missing cookie, bad signature, expired, deleted user) -
    for a route that behaves differently based on whether someone happens
    to be signed in, rather than requiring it.
    """
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    try:
        user_id = _decode_user_id(token)
    except HTTPException:
        return None

    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        return result.scalar_one_or_none()


async def get_current_user(request: Request) -> User:
    """FastAPI dependency - every /api/* route in settings.py/workspace.py
    takes this. Verifies the JWT's signature and expiry (jwt.decode
    checks `exp` itself, so an expired-but-otherwise-valid token still
    raises PyJWTError above), then loads the real User row - a session for a
    since-deleted user fails here too, not just a forged/expired token.
    """
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="Not signed in")
    user_id = _decode_user_id(token)

    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user: User | None = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail="Session refers to a deleted account")
    return user


CurrentUser = Depends(get_current_user)
