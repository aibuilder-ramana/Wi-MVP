"""What happens right after a user connects Google (main.py's /auth/callback).
Both calls run as background tasks: nothing user-facing waits on them, and a
failure is logged, not raised."""
import logging

import httpx

from wi_common.security.service_auth import service_headers
from wi_web_service.config import get_settings

logger = logging.getLogger("wi_web_service.api.google_connected")


async def register_gmail_watch(user_id: str) -> None:
    """Asks wi_connectors to register the Gmail push watch, so new mail
    arrives in real time from the first connection. Safe on every connect
    or reconnect (watch() is idempotent). On a first connect wi_connectors
    also queues the catch-up sync (last INGESTION_GMAIL_CATCHUP_DAYS of
    mail). Wi ingestion independently repairs missing or expired watches."""
    urls = get_settings().admin
    try:
        async with httpx.AsyncClient(timeout=30.0, headers=service_headers()) as client:
            response = await client.post(f"{urls.ingestion_url}/push/gmail/watch/{user_id}")
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Invalid Google watch response")
        for source, outcome in (("gmail", result), ("calendar", result.get("calendar"))):
            if not isinstance(outcome, dict) or not outcome.get("status"):
                logger.warning("Missing Google %s subscription result", source)
            elif outcome.get("status") in {"error", "retry_later", "not_configured", "reauth_required"}:
                logger.warning("Google %s subscription pending (%s)", source, outcome["status"])
    except (httpx.HTTPError, ValueError):
        logger.warning("failed to register Google watches for user=%s", user_id)


async def notify_google_connected(user_id: str) -> None:
    """Tells wi-super-root the connection is live, so it can send the
    "you're connected" WhatsApp message and replay the question that
    triggered the connect link. A no-op server-side for accounts without
    a phone number. Generous timeout: the replay runs a real agent turn."""
    urls = get_settings().admin
    try:
        async with httpx.AsyncClient(timeout=30.0, headers=service_headers()) as client:
            response = await client.post(f"{urls.super_root_url}/internal/google-connected", json={"user_id": user_id})
        response.raise_for_status()
    except httpx.HTTPError:
        logger.exception("failed to notify wi-super-root of google connection for user=%s", user_id)
