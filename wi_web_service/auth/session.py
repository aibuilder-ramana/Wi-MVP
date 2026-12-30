"""Signed session cookie: a JWT (PyJWT; python-jose was dropped 2026-11-12
for an unfixed vulnerability) rather than a hand-rolled signing scheme. Stateless by
design (no server-side session table). Sign-out still ends sessions
server-side: it stamps users.sessions_revoked_at, and any token issued at or
before that moment is refused (OWASP ASVS 3.3.1) - on every device.
"""
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, Request, Response
from jwt import PyJWTError
from sqlalchemy import select

from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.security.session import JWT_ALGORITHM, signed_in_row
from wi_web_service.auth.cookie_domain import cookie_domain
from wi_web_service.config import get_settings

SESSION_COOKIE = "wi_session"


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
        domain=cookie_domain(),
    )


def clear_session_cookie(response: Response) -> None:
    # Must match issue_session_cookie's domain= exactly (both use cookie_domain()) - delete_cookie
    # with a different (or missing) Domain attribute doesn't clear the
    # real cookie, it just sets an unrelated second one, leaving the
    # original behind.
    settings = get_settings().session
    # Same flags as when it was set: the clearing Set-Cookie header must be
    # Secure and HttpOnly too, or a scanner reports a cookie without them
    # (CASA 2.3.1 / 2.3.2).
    response.delete_cookie(
        SESSION_COOKIE, domain=cookie_domain(), secure=True, httponly=True, samesite="lax",
    )


def _decode(token: str) -> tuple[uuid.UUID, int]:
    """(user_id, issued-at epoch seconds) from a valid session token."""
    settings = get_settings().session
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[JWT_ALGORITHM])
    except PyJWTError as error:
        raise HTTPException(status_code=401, detail="Invalid or expired session") from error
    subject = payload.get("sub")
    issued_at = payload.get("iat")
    if not subject or not isinstance(issued_at, int):
        raise HTTPException(status_code=401, detail="Invalid session")
    return uuid.UUID(subject), issued_at


def _decode_user_id(token: str) -> uuid.UUID:
    return _decode(token)[0]


def _revoked(user: User, issued_at: int) -> bool:
    """True for a token issued at or before the user's last sign-out."""
    revoked_at = user.sessions_revoked_at
    return revoked_at is not None and issued_at <= int(revoked_at.timestamp())


async def revoke_sessions(request: Request) -> None:
    """Sign-out: end every session of the user this cookie belongs to. A
    missing, invalid or already-revoked cookie is a no-op."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return
    try:
        user_id, _issued_at = _decode(token)
    except HTTPException:
        return
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        if user is not None:
            user.sessions_revoked_at = datetime.now(UTC)


def _is_guest(user: User) -> bool:
    """A guest account (auth/guest.py) never has a session: it signs in with
    Google first. Checked here too, so no session can ever stand for one."""
    return bool((getattr(user, "preferences", None) or {}).get("guest"))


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
        user_id, issued_at = _decode(token)
    except HTTPException:
        return None

    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user: User | None = result.scalar_one_or_none()
    if user is None or _revoked(user, issued_at) or _is_guest(user):
        return None
    return user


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
    user_id, issued_at = _decode(token)

    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user: User | None = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=401, detail="Session refers to a deleted account")
    if _revoked(user, issued_at):
        raise HTTPException(status_code=401, detail="Signed out")
    if _is_guest(user):
        raise HTTPException(status_code=401, detail="Not signed in")
    return user


CurrentUser = Depends(get_current_user)


__all__ = [
    "CurrentUser",
    "JWT_ALGORITHM",
    "SESSION_COOKIE",
    "clear_session_cookie",
    "get_current_user",
    "get_signed_in_user_or_none",
    "issue_session_cookie",
    "revoke_sessions",
    "signed_in_row",
]
