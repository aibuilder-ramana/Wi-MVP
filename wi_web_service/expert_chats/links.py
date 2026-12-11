"""GET /c/{token}: the short link that signs a user in and opens their chat.
Behind EXPERT_CHATS_ENABLED (404 when off).

- Valid link: a fresh session cookie for the link's user (it replaces any
  other user's session: the link is the explicit intent) and a 303 to
  /experts/chat?c={chat_id}, or /experts/chats for a link without a chat.
- Unknown, expired or no longer valid: a 303 to /experts/login, with
  next=/experts/chat?c={chat_id} when the link named a chat.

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

from fastapi import APIRouter, Depends
from fastapi.responses import RedirectResponse

from wi_common.db.session import db_manager
from wi_common.security.gate import ChatLinkResolution

from ..auth.session import issue_session_cookie
from ..config import get_settings
from ..expert_gate.links import resolve_chat_link as resolve_chat_link_on_expert_server
from . import service
from .deps import require_chats_enabled

logger = logging.getLogger("wi_web_service.expert_chats")



def _require_chats_enabled_here() -> None:
    """With the expert gate on, wi-expert owns the link (and its own
    EXPERT_CHATS_ENABLED); this service only issues the session."""
    if not get_settings().app.expert_server_enabled:
        require_chats_enabled()


router = APIRouter(tags=["expert-chats-links"], dependencies=[Depends(_require_chats_enabled_here)])

LOGIN_PATH = "/experts/login"
CHATS_PATH = "/experts/chats"


def chat_path(chat_id: uuid.UUID) -> str:
    return f"/experts/chat?{urlencode({'c': str(chat_id)})}"


def login_path(chat_id: uuid.UUID | None) -> str:
    """The OTP login, coming back to the chat afterwards when known. `next`
    is always one of our own paths, never anything the request carried."""
    if chat_id is None:
        return LOGIN_PATH
    return f"{LOGIN_PATH}?{urlencode({'next': chat_path(chat_id)})}"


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
    found: service.LinkResolution | ChatLinkResolution
    if get_settings().app.expert_server_enabled:
        found = await resolve_chat_link_on_expert_server(token)
    else:
        async with db_manager.session() as session:
            found = await service.resolve_chat_link(session, token)
    if found.user_id is None:
        logger.info("expert chat link refused",
                    extra={"reason": found.reason, "chat_id": str(found.chat_id) if found.chat_id else None})
        return _redirect(login_path(found.chat_id))
    response = _redirect(chat_path(found.chat_id) if found.chat_id else CHATS_PATH)
    # A new signed cookie for this user: whatever session the browser held
    # (another user's, or a stale one) is replaced, never reused.
    issue_session_cookie(response, found.user_id)
    logger.info("expert chat link used",
                extra={"user_id": str(found.user_id), "chat_id": str(found.chat_id) if found.chat_id else None})
    return response
