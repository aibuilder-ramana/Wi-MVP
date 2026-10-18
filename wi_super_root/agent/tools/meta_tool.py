"""Outbound send for the direct Meta Graph API WhatsApp integration -
placed in tools/ per explicit direction, even though it's not an LLM-
selectable @tool (sending the final reply always happens, it's never the
LLM's own judgment call to make) - this is the one place that actually
calls out to Meta, used by meta_webhook.py after the agent has already
produced its answer.

Trimmed down (2026-10, when wi_super_root became agent-only) from the old
meta/sender.py - that file's carousel/list/group-management sends existed
for the old pipeline's recommendation-carousel and group-chat features,
neither of which the new agent produces yet (it returns plain text).
Only the plain text send survives; carousels/groups can come back as
their own tool(s) later if the agent regains that capability.
"""
import logging

import httpx

from ..config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.meta_tool")


def _graph_url(path: str) -> str:
    settings = get_settings().meta_whatsapp
    return f"https://graph.facebook.com/{settings.api_version}/{settings.phone_number_id}/{path}"


def send_text_message(to_number: str, body: str) -> str | None:
    """Returns the sent message's wamid, or None if the send failed or
    credentials aren't configured (callers that chain sends just skip
    waiting on a None).
    """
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
