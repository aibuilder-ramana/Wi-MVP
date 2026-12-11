"""GET /c/{token} with the gate on: the link is looked up in wi-expert.

The gate keeps the part only it can do (issuing the session cookie and the
redirect, expert_chats/links.py); wi-expert owns the table the link lives in.
The token goes in a POST body, never in a URL that could be logged. 404 from
wi-expert means no such link. wi-expert down is a 502: a signed-in session is
never granted on a guess.
"""
import logging

import httpx
from fastapi import HTTPException

from wi_common.security.gate import RESOLVE_LINK_PATH, ChatLinkRequest, ChatLinkResolution
from wi_common.security.service_auth import service_headers

from .proxy import CONNECT_SECONDS, get_client

logger = logging.getLogger("wi_web_service.expert_gate")

_TIMEOUT = httpx.Timeout(connect=CONNECT_SECONDS, read=10.0, write=10.0, pool=CONNECT_SECONDS)


async def resolve_chat_link(token: str) -> ChatLinkResolution:
    try:
        response = await get_client().post(
            RESOLVE_LINK_PATH, json=ChatLinkRequest(token=token).model_dump(), headers=service_headers(),
            timeout=_TIMEOUT,
        )
    except httpx.HTTPError as error:
        logger.error("expert server unavailable", extra={"route": RESOLVE_LINK_PATH, "error": type(error).__name__})
        raise HTTPException(status_code=502, detail="expert_server_unavailable") from error
    if response.status_code == 404:
        return ChatLinkResolution(reason="unknown")
    if response.status_code != 200:
        logger.error("expert server refused a link lookup", extra={"status": response.status_code})
        raise HTTPException(status_code=502, detail="expert_server_unavailable")
    return ChatLinkResolution.model_validate(response.json())
