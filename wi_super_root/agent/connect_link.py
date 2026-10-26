"""Mints a WhatsAppConnectToken and builds the clickable URL for it -
shared by onboarding_tools.py's start_google_connect and pipeline.py's
GOOGLE_NOT_CONNECTED branch, so there's exactly one place that knows the
URL shape (wi_web_service's GET /connect/whatsapp/{token}).
"""
import uuid

from wi_data_access.utils.connect_token import create_whatsapp_connect_token
from wi_data_access.utils.database import db_manager

from .config import get_settings


async def build_connect_link(user_id: uuid.UUID, ttl_minutes: int = 30) -> str:
    async with db_manager.session() as session:
        token = await create_whatsapp_connect_token(session, user_id, ttl_minutes)
    base_url = get_settings().app.web_service_url.rstrip("/")
    return f"{base_url}/connect/whatsapp/{token}"


async def build_google_connect_prompt(user_id: uuid.UUID) -> str:
    link = await build_connect_link(user_id)
    return f"You haven't connected Google yet - connect here: {link}"
