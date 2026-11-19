"""Ops endpoints for operators, not users. Every route needs the
X-Service-Token header (INTERNAL_SERVICE_TOKEN).

DELETE /internal/ops/accounts/by-phone/{phone}
    Deletes everything for a phone number, exactly like the user pressing
    "Delete account" (api/account_deletion.py): stops the Gmail watch,
    revokes Google access, then wi-super-root deletes the WhatsApp threads,
    the knowledge graph and the user row, which cascades to every
    user-linked table (nudges, suggestions, documents, events...). Then it
    checks that nothing is left and says so in the response.

    Use scripts/delete_account.sh, which reads the token from Railway.
"""
import logging
import uuid
from typing import List

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from wi_common.db.session import db_manager
from wi_common.security.service_auth import require_service_token, service_headers
from wi_common.utils.phone import national_number

from ..config import get_settings
from .account_deletion import AccountDeletionFailed, delete_account

logger = logging.getLogger("wi_web_service.ops")

router = APIRouter(prefix="/internal/ops", tags=["ops"], dependencies=[Depends(require_service_token)])


async def _user_ids_for(national: str) -> list[uuid.UUID]:
    async with db_manager.session() as session:
        rows = await session.execute(
            text("SELECT id FROM users WHERE right(regexp_replace(phone_number, '\\D', '', 'g'), 10) = :n"),
            {"n": national},
        )
        return [row[0] for row in rows]


async def _rows_left(user_ids: list[uuid.UUID], national: str) -> dict[str, int]:
    """Every table with a user_id column, plus the WhatsApp threads keyed by
    phone. Empty means nothing is left."""
    left: dict[str, int] = {}
    async with db_manager.session() as session:
        tables = [r[0] for r in await session.execute(text(
            "SELECT table_name FROM information_schema.columns WHERE column_name = 'user_id' AND table_schema = 'public'"
        ))]
        for user_id in user_ids:
            for table in tables:
                count = (await session.execute(
                    text(f'SELECT count(*) FROM "{table}" WHERE user_id::text = :u'),  # noqa: S608  # nosec B608 - names from information_schema
                    {"u": str(user_id)},
                )).scalar()
                if count:
                    left[table] = left.get(table, 0) + count
        threads = (await session.execute(
            text("SELECT count(*) FROM checkpoints WHERE thread_id LIKE :pat OR thread_id = ANY(:ids)"),
            {"pat": f"%{national}", "ids": [str(u) for u in user_ids]},
        )).scalar()
        if threads:
            left["whatsapp_threads"] = threads
        if await _user_ids_for(national):
            left["users"] = len(await _user_ids_for(national))
    return left


@router.delete("/accounts/by-phone/{phone_number}", response_model=dict)
async def delete_account_by_phone(phone_number: str) -> dict[str, object]:
    national = national_number(phone_number)
    if len(national) < 7:
        raise HTTPException(status_code=400, detail="not a phone number")

    user_ids = await _user_ids_for(national)
    for user_id in user_ids:
        try:
            await delete_account(user_id)
        except AccountDeletionFailed as error:
            logger.error("ops account deletion failed", extra={"user_id": str(user_id)})
            raise HTTPException(status_code=503, detail=f"deletion failed, safe to retry: {error}") from error

    # The pre-signup WhatsApp thread exists even without an account.
    super_root_url = get_settings().admin.super_root_url
    async with httpx.AsyncClient(timeout=60.0, headers=service_headers()) as client:
        response = await client.delete(f"{super_root_url}/internal/users/by-phone/{national}")
        response.raise_for_status()

    left = await _rows_left(user_ids, national)
    logger.info("ops account deletion done", extra={"accounts_deleted": len(user_ids), "complete": not left})
    return {
        "phone": f"****{national[-4:]}",
        "accounts_deleted": len(user_ids),
        "complete": not left,
        "left": left,
    }
