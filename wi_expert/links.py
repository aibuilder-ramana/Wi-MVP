"""POST /internal/expert-chats/links/resolve: the gate's /c/{token} asks
whether a chat link is valid (01-tecnica §7, wi_common.security.gate).

The lookup is expert_chats/service.resolve_chat_link, the same code the web's
GET /c/{token} used. The gate keeps the other half (issuing the session
cookie and the redirect) because only it authenticates browsers. 404 means no
such link: it is also what an unknown token and a switched-off
EXPERT_CHATS_ENABLED answer, so the browser goes to the login. The token is a
bearer credential: it arrives in the body and is never logged.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException

from wi_common.db.session import db_manager
from wi_common.security.gate import RESOLVE_LINK_PATH, ChatLinkRequest, ChatLinkResolution
from wi_common.security.service_auth import require_service_token

from .expert_chats import service
from .expert_chats.deps import require_chats_enabled

logger = logging.getLogger("wi_expert.expert_chats")

router = APIRouter(tags=["expert-chats-links"], dependencies=[Depends(require_chats_enabled), Depends(require_service_token)])


@router.post(RESOLVE_LINK_PATH, response_model=ChatLinkResolution)
async def resolve_link(body: ChatLinkRequest) -> ChatLinkResolution:
    async with db_manager.session() as session:
        found = await service.resolve_chat_link(session, body.token)
    if found.reason == "unknown":
        raise HTTPException(status_code=404, detail="Not Found")
    return ChatLinkResolution(user_id=found.user_id, chat_id=found.chat_id, reason=found.reason)
