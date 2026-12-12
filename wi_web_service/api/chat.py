"""The website's chat with Wi (/experts/wi): the same conversation as
WhatsApp, run by wi-super-root.

    POST /api/chat/messages   a typed message or a tapped button's id - waits for Wi's answer
    GET  /api/chat/messages   the conversation's latest messages
    GET  /api/chat/waiting    what Wi is waiting on the user for ("Waiting on you")

Each call is passed to wi-super-root's /internal/web/* as the signed-in
user, with the service token. Nothing here reads or keeps message text.
"""
import logging
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from wi_common.db.models import User
from wi_common.security.service_auth import service_headers

from ..auth import rate_limit
from ..auth.session import CurrentUser
from ..config import get_settings

router = APIRouter(prefix="/api/chat", tags=["chat"])
logger = logging.getLogger("wi_web_service.api.chat")

# wi-super-root stops a turn after 180s (AGENT_TURN_TIMEOUT_SECONDS) and still
# answers; this only covers a call that never comes back.
SEND_TIMEOUT_SECONDS = 210.0
READ_TIMEOUT_SECONDS = 30.0
MESSAGES_PER_MINUTE = 20

UNAVAILABLE = "Wi couldn't answer just now. Please try again in a moment."


class SendRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


async def _call(method: str, path: str, timeout: float, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{get_settings().admin.super_root_url}/internal/web/{path}"
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=service_headers()) as client:
            response = await client.request(method, url, json=payload)
    except httpx.HTTPError as error:
        logger.warning("chat call failed", extra={"path": path.split("/")[0]}, exc_info=True)
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from error
    if response.status_code == 409:
        # The account has no WhatsApp number: the conversation is keyed by it.
        raise HTTPException(status_code=409, detail={"code": "no_whatsapp"})
    if response.status_code >= 400:
        logger.warning("chat call refused", extra={"path": path.split("/")[0], "status": response.status_code})
        raise HTTPException(status_code=503, detail=UNAVAILABLE)
    data: dict[str, Any] = response.json()
    return data


@router.post("/messages", response_model=dict)
async def send_message(body: SendRequest, user: User = CurrentUser) -> dict[str, Any]:
    if not await rate_limit.check_and_increment(f"chat:{user.id}", MESSAGES_PER_MINUTE, 60):
        raise HTTPException(status_code=429, detail="Too many messages. Please wait a minute.")
    return await _call("POST", "messages", SEND_TIMEOUT_SECONDS, {"user_id": str(user.id), "text": body.text})


@router.get("/messages", response_model=dict)
async def get_messages(user: User = CurrentUser) -> dict[str, Any]:
    return await _call("GET", f"messages/{user.id}", READ_TIMEOUT_SECONDS)


@router.get("/waiting", response_model=dict)
async def get_waiting(user: User = CurrentUser) -> dict[str, Any]:
    return await _call("GET", f"waiting/{user.id}", READ_TIMEOUT_SECONDS)
