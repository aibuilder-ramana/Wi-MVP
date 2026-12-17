"""GET /c/{token}: the short link that signs a user in and opens their chat.

The link lives in wi-expert (its table, its EXPERT_CHATS_ENABLED); this
service keeps the half only it can do, because it is the only one that
authenticates browsers: issuing the session cookie and the redirect. The
token goes to wi-expert in a POST body (RESOLVE_LINK_PATH), never in a URL
that could be logged.

- Valid link: a fresh session cookie for the link's user (it replaces any
  other user's session: the link is the explicit intent) and one 303 to where
  that person reads the chat (owner, 2026-12-17): the expert of the chat to
  /experts/chats/{chat_id}, its user to the user app's /expert-chat?chat=..;
  /experts/chats for a link without a chat.
- Unknown, expired or no longer valid (and every link while wi-expert has the
  chats off: it answers 404): a 303 to the user app's WhatsApp sign-in
  (/?signup), with next=/experts/chats/{chat_id} when the link named a chat.
- wi-expert down or answering an error: 502. A session is never granted on a
  guess.

Every redirect target is a fixed internal path built here from a UUID; nothing
from the request (query, headers) ever reaches a Location, so there is no open
redirect. The token is a bearer credential: it is never logged (only user and
chat ids are), the access log and traces mask /c/<token> (llm_gateway.pii),
and the answer is no-store and no-referrer. The per-IP rate limit is main.py's
public-endpoint limit ("/c/" is one of its prefixes).
"""
import logging
import uuid
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse

from wi_common.db.models import ExpertChat
from wi_common.db.session import db_manager
from wi_common.security.gate import RESOLVE_LINK_PATH, ChatLinkRequest, ChatLinkResolution
from wi_common.security.service_auth import service_headers
from wi_web_service.auth.session import issue_session_cookie
from wi_web_service.experts.gate.proxy import CONNECT_SECONDS, get_client

logger = logging.getLogger("wi_web_service.experts.gate")

router = APIRouter(tags=["expert-chats-links"])

CHATS_PATH = "/experts/chats"

_TIMEOUT = httpx.Timeout(connect=CONNECT_SECONDS, read=10.0, write=10.0, pool=CONNECT_SECONDS)


def chat_path(chat_id: uuid.UUID) -> str:
    return f"{CHATS_PATH}/{chat_id}"


def user_chat_path(chat_id: uuid.UUID) -> str:
    return f"/expert-chat?{urlencode({'chat': str(chat_id)})}"


async def path_for(user_id: uuid.UUID, chat_id: uuid.UUID) -> str:
    """The chat where this person reads it: the user app for its user, the expert app otherwise."""
    async with db_manager.session() as session:
        chat = await session.get(ExpertChat, chat_id)
    return user_chat_path(chat_id) if chat is not None and chat.user_id == user_id else chat_path(chat_id)


def login_path(chat_id: uuid.UUID | None) -> str:
    """The user app's WhatsApp sign-in, coming back to the chat afterwards when known. `next`
    is always one of our own paths, never anything the request carried."""
    return f"/?{urlencode({'signup': '', 'next': chat_path(chat_id) if chat_id else CHATS_PATH})}"


async def resolve_chat_link(token: str) -> ChatLinkResolution:
    """Asks wi-expert what the link is. 404 there means no such link."""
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


def _redirect(location: str) -> RedirectResponse:
    response = RedirectResponse(location, status_code=303)
    # The URL holds a bearer token: never cached anywhere, never sent onward
    # as a Referer. Set here, so the hardening middleware's defaults
    # (setdefault) don't replace them.
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@router.get("/c/{token}", include_in_schema=False)
async def open_chat_link(token: str) -> RedirectResponse:
    found = await resolve_chat_link(token)
    if found.user_id is None:
        logger.info("expert chat link refused",
                    extra={"reason": found.reason, "chat_id": str(found.chat_id) if found.chat_id else None})
        return _redirect(login_path(found.chat_id))
    response = _redirect(await path_for(found.user_id, found.chat_id) if found.chat_id else CHATS_PATH)
    # A new signed cookie for this user: whatever session the browser held
    # (another user's, or a stale one) is replaced, never reused.
    issue_session_cookie(response, found.user_id)
    logger.info("expert chat link used",
                extra={"user_id": str(found.user_id), "chat_id": str(found.chat_id) if found.chat_id else None})
    return response
