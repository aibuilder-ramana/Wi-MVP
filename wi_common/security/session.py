"""Shared signed-session primitives (S01).

Only what more than one service needs: the JWT algorithm and the
"signed-in user's row" check. Issuing and clearing the cookie stay in
wi-web-service (`wi_web_service/auth/session.py`), the only service that
authenticates browsers; wi-expert will receive the user id from the gate.
"""
import uuid

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import User

JWT_ALGORITHM = "HS256"


async def signed_in_row(session: AsyncSession, user: User) -> User:
    """The signed-in user's row, re-read in this session for an update.
    Missing only if the account was deleted mid-request: treated as
    signed out."""
    db_user = await session.get(User, user.id)
    if db_user is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    return db_user


__all__ = ["JWT_ALGORITHM", "signed_in_row"]
