"""WhatsApp notices of a booked call, sent through wi-super-root
(POST /internal/notify-users), which owns the WhatsApp client. The jobs
(jobs.py) decide when; outside the 24-hour window a plain message is not
delivered (no approved template yet)."""
import logging
import uuid

import httpx

from wi_common.security.service_auth import service_headers

from ..config import get_settings

logger = logging.getLogger("wi_expert.expert_calendar.booked")


async def notify(messages: list[tuple[uuid.UUID, str]]) -> list[bool]:
    """Each message to its user on WhatsApp, through wi-super-root. True per message
    WhatsApp accepted. Raises when wi-super-root can't be reached (the job retries)."""
    url = f"{get_settings().admin.super_root_url.rstrip('/')}/internal/notify-users"
    payload = {"messages": [{"user_id": str(user_id), "text": text} for user_id, text in messages]}
    async with httpx.AsyncClient(timeout=20.0, headers=service_headers()) as client:
        response = await client.post(url, json=payload)
    response.raise_for_status()
    return [bool(x) for x in response.json().get("sent", [])]
