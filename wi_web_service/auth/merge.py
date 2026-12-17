"""Asks wi-super-root to fold one account into another (its
/internal/accounts/merge, wi_super_root/accounts.py): a guest signing in with
a Google account that already has a Wi account, or a Google account
registering a WhatsApp number that already has one."""
import logging
import uuid

import httpx

from wi_common.security.service_auth import service_headers
from wi_web_service.config import get_settings

logger = logging.getLogger("wi_web_service.auth.merge")

MERGE_TIMEOUT_SECONDS = 60.0


async def merge_accounts(from_user_id: uuid.UUID, into_user_id: uuid.UUID) -> bool:
    """True when wi-super-root merged them; False (logged) otherwise."""
    url = f"{get_settings().admin.super_root_url}/internal/accounts/merge"
    try:
        async with httpx.AsyncClient(timeout=MERGE_TIMEOUT_SECONDS, headers=service_headers()) as client:
            response = await client.post(url, json={"from_user_id": str(from_user_id), "into_user_id": str(into_user_id)})
    except httpx.HTTPError:
        logger.warning("account merge failed", exc_info=True)
        return False
    if response.status_code >= 400:
        logger.warning("account merge refused", extra={"status": response.status_code})
        return False
    return True
