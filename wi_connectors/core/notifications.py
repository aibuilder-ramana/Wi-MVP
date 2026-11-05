"""Proactive (out-of-band) user notifications triggered from within the
ingestion pipeline itself - not a reply to an inbound message, unlike
every other WhatsApp send in this codebase until now (wi_super_root's
and wi_demo's senders only ever fire in response to something the user
just asked). wi_connectors is where a Google refresh-token failure is
actually detected (sync/connections.py, during both the recurring cron
sweep and any on-demand sync), so it sends that notification directly
via wi_meta's shared client rather than calling out to another service
over HTTP just to send one WhatsApp message.
"""
import logging

from sqlalchemy import select
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_meta import MetaWhatsAppClient

from wi_connectors.config import get_settings

logger = logging.getLogger("wi_connectors.core.notifications")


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
        client = MetaWhatsAppClient(get_settings().meta_whatsapp)
        client.send_text_message(
            phone_number,
            "Your Google account connection has stopped working, so I can't check your email/calendar "
            "right now. Please reconnect it on the Wi web app to keep getting answers.",
        )
    except Exception:
        logger.exception("failed to send reconnect-required notification for user %s", user_id)
