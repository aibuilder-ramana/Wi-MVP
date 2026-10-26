"""Mints a stateless, signed connect link and builds the clickable URL for
it - shared by onboarding_tools.py's start_google_connect and
_google_connection.py's not_connected_message, so there's exactly one
place that knows the URL shape (wi_web_service's GET
/connect/whatsapp/{token}). No database write here at all (2026-10-26) -
see wi_data_access.utils.whatsapp_signing's module docstring for why.
"""
import uuid

from wi_data_access.utils.whatsapp_signing import mint_token

from .config import get_settings

_PURPOSE = "connect"


async def build_connect_link(user_id: uuid.UUID) -> str:
    token = mint_token(_PURPOSE, user_id)
    base_url = get_settings().app.web_service_url.rstrip("/")
    return f"{base_url}/connect/whatsapp/{token}"


async def build_google_connect_prompt(user_id: uuid.UUID) -> str:
    link = await build_connect_link(user_id)
    return f"You haven't connected Google yet - connect here: {link}"
