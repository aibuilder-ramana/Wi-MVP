"""Outbound send for the direct Meta Graph API WhatsApp integration -
same shape as wi_super_root/agent/tools/meta_tool.py, just wi_demo's own
copy since the two services don't share code.
"""
import logging

import httpx

from .config import get_settings

logger = logging.getLogger("wi_demo.meta_sender")


def _graph_url(path: str) -> str:
    settings = get_settings().meta_whatsapp
    return f"https://graph.facebook.com/{settings.api_version}/{settings.phone_number_id}/{path}"


def send_text_message(to_number: str, body: str) -> str | None:
    settings = get_settings().meta_whatsapp
    if not settings.access_token or not settings.phone_number_id:
        logger.warning("META_WHATSAPP_ACCESS_TOKEN/PHONE_NUMBER_ID not configured - skipping send")
        return None

    response = httpx.post(
        _graph_url("messages"),
        headers={"Authorization": f"Bearer {settings.access_token}"},
        json={
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "text",
            "text": {"body": body},
        },
        timeout=20.0,
    )
    if response.is_error:
        logger.error(
            "meta whatsapp send failed",
            extra={"status_code": response.status_code, "response_body": response.text},
        )
        return None
    response.raise_for_status()
    messages = response.json().get("messages") or []
    return messages[0]["id"] if messages else None
