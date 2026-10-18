"""Proactive (out-of-band) user notifications triggered from within the
ingestion pipeline itself - not a reply to an inbound message, unlike
every other WhatsApp send in this codebase until now (wi_super_root's
and wi_demo's senders only ever fire in response to something the user
just asked). wi_ingestion is where a Google refresh-token failure is
actually detected (sync/connections.py, during both the recurring cron
sweep and any on-demand sync), so it gets its own small Meta sender
rather than calling out to another service over HTTP just to send one
WhatsApp message.
"""
import logging

import httpx
from sqlalchemy import select
from wi_data_access.models import User
from wi_data_access.utils.database import db_manager

from .config import get_settings

logger = logging.getLogger("wi_ingestion.notifications")


def _graph_url(path: str) -> str:
    settings = get_settings().meta_whatsapp
    return f"https://graph.facebook.com/{settings.api_version}/{settings.phone_number_id}/{path}"


def send_text_message(to_number: str, body: str) -> None:
    settings = get_settings().meta_whatsapp
    if not settings.access_token or not settings.phone_number_id:
        logger.warning("META_WHATSAPP_ACCESS_TOKEN/PHONE_NUMBER_ID not configured - skipping notification send")
        return
    response = httpx.post(
        _graph_url("messages"),
        headers={"Authorization": f"Bearer {settings.access_token}"},
        json={"messaging_product": "whatsapp", "to": to_number, "type": "text", "text": {"body": body}},
        timeout=20.0,
    )
    if response.is_error:
        logger.error(
            "meta whatsapp notification send failed",
            extra={"status_code": response.status_code, "response_body": response.text},
        )


async def notify_reconnect_required(user_id) -> None:
    """Best-effort - a failure here must never break the sync pass that
    triggered it (see connections.py's caller, which only logs on
    exception here, same reasoning as every other notification
    try/except in this codebase: the real sync work matters more than
    this side-channel succeeding).
    """
    try:
        async with db_manager.session() as session:
            phone_number = (await session.execute(
                select(User.phone_number).where(User.id == user_id)
            )).scalar()
        if not phone_number:
            logger.warning("can't notify user %s to reconnect Google - no phone number on file", user_id)
            return
        send_text_message(
            phone_number,
            "Your Google account connection has stopped working, so I can't check your email/calendar "
            "right now. Please reconnect it on the Wi web app to keep getting answers.",
        )
    except Exception:
        logger.exception("failed to send reconnect-required notification for user %s", user_id)
