"""The user's Google accounts, for the Connectors page.

    GET  /api/google-accounts                 every Google account: the primary one (sign-in) first
    POST /api/google-accounts/{id}/primary    make a connected Google account the primary one
    POST /api/google-accounts/{id}/disconnect stop Wi's access to that one account (sign-in stays)

The primary Google account is users.google_sub (wi_common/google/accounts.py):
the one the user signs in with. The others are the GoogleConnection rows
(Gmail and Calendar access); the primary one may be one of them too, or a
sign-in only (no Gmail/Calendar access yet). Connecting another account is
the existing /api/connectors/google/connect.
"""
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.db.session import db_manager
from wi_common.google.accounts import PrimaryTaken, make_primary

from ..auth.session import CurrentUser
from .account_deletion import end_google_connection

router = APIRouter(prefix="/api/google-accounts", tags=["google-accounts"])

_STATUS = {GoogleConnectionStatus.ACTIVE: "connected", GoogleConnectionStatus.REAUTH_REQUIRED: "reconnect"}


def _access(scopes: list[str]) -> list[str]:
    joined = " ".join(scopes)
    return [label for key, label in (("gmail", "Gmail"), ("calendar", "Calendar")) if key in joined]


async def _accounts(user_id: uuid.UUID) -> dict[str, Any]:
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=401, detail="Not signed in")
        rows = (await session.execute(
            select(GoogleConnection).where(GoogleConnection.user_id == user_id,
                                           GoogleConnection.status != GoogleConnectionStatus.DISCONNECTED)
            .order_by(GoogleConnection.connected_at)
        )).scalars().all()
    accounts = [{"id": str(c.id), "email": c.google_email, "primary": c.google_subject_id == user.google_sub,
                 "status": _STATUS.get(c.status, "reconnect"), "access": _access(c.granted_scopes or [])}
                for c in rows]
    if user.google_sub and not any(a["primary"] for a in accounts):
        # Signed in with Google, no Gmail/Calendar access from that account yet.
        accounts.append({"id": None, "email": user.email, "primary": True, "status": "sign_in_only", "access": []})
    accounts.sort(key=lambda a: not a["primary"])
    return {"accounts": accounts}


@router.get("", response_model=dict)
async def list_accounts(user: User = CurrentUser) -> dict[str, Any]:
    return await _accounts(user.id)


@router.post("/{connection_id}/primary", response_model=dict)
async def set_primary(connection_id: uuid.UUID, user: User = CurrentUser) -> dict[str, Any]:
    async with db_manager.session() as session:
        connection = await session.get(GoogleConnection, connection_id)
        if connection is None or connection.user_id != user.id or connection.status == GoogleConnectionStatus.DISCONNECTED:
            raise HTTPException(status_code=404, detail="No such Google account.")
        account = await session.get(User, user.id)
        if account is None:
            raise HTTPException(status_code=401, detail="Not signed in")
        try:
            await make_primary(session, account, connection.google_subject_id, connection.google_email)
        except PrimaryTaken as error:
            raise HTTPException(status_code=409, detail="That Google account is already the main account of another Wi account.") from error
        await session.commit()
    return await _accounts(user.id)


@router.post("/{connection_id}/disconnect", response_model=dict)
async def disconnect(connection_id: uuid.UUID, user: User = CurrentUser) -> dict[str, Any]:
    """Gmail/Calendar access from this one account ends; the others stay. A
    primary account stays the sign-in (users.google_sub is kept)."""
    async with db_manager.session() as session:
        connection = await session.get(GoogleConnection, connection_id)
        if connection is None or connection.user_id != user.id or connection.status == GoogleConnectionStatus.DISCONNECTED:
            raise HTTPException(status_code=404, detail="No such Google account.")
        connection.status = GoogleConnectionStatus.DISCONNECTED
        connection.disconnected_at = datetime.now(UTC)
        await session.commit()
    await end_google_connection(connection_id, user.id)
    return await _accounts(user.id)
