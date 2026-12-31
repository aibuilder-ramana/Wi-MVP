"""Who is calling wi-expert (01-tecnica §4).

wi-expert authenticates no browser. wi-web-service (the gate) does, and sends
the user it resolved in X-Wi-User-Id together with the shared service token.
The id is trusted only with a valid token (otherwise anyone who reaches the
private network could be anyone), and the user row is read here, so a deleted
account is refused as it is on the web. Revoked sessions are the gate's check:
it never forwards a request for one.
"""
import uuid
from collections.abc import AsyncIterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from wi_common import credits
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.security.gate import USER_ID_HEADER
from wi_common.security.service_auth import SERVICE_TOKEN_HEADER, service_token_ok


def _user_id(request: Request) -> uuid.UUID | None:
    """The forwarded user id, only when the service token is valid."""
    if not service_token_ok(request.headers.get(SERVICE_TOKEN_HEADER)):
        return None
    raw = request.headers.get(USER_ID_HEADER)
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


async def get_signed_in_user_or_none(request: Request) -> User | None:
    """The user, or None for any failure: for a route that works with or
    without one (Google's return trip)."""
    user_id = _user_id(request)
    if user_id is None:
        return None
    async with db_manager.session() as session:
        user: User | None = (await session.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    return user


async def get_current_user(request: Request) -> User:
    """FastAPI dependency of every signed-in route. Same answers as the web's."""
    if _user_id(request) is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    user = await get_signed_in_user_or_none(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Session refers to a deleted account")
    return user


CurrentUser = Depends(get_current_user)

__all__ = ["CurrentUser", "get_current_user", "get_signed_in_user_or_none"]


async def training_user(user: User = CurrentUser) -> AsyncIterator[User]:
    """Only explicit AI actions opt in. Exceptions skip the debit."""
    async with credits.action(user.id):
        yield user


TrainingUser = Depends(training_user, scope="function")
