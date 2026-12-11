"""POST /internal/expert-chats/links/resolve: the gate's /c/{token} asks
whether a chat link is valid (01-tecnica §7, wi_common.security.gate).

A stub until S03 moves the real lookup (expert_chats/service.resolve_chat_link):
every token is "no such link" (404), which sends the browser to the login.
"""
from fastapi import APIRouter, HTTPException

from wi_common.security.gate import RESOLVE_LINK_PATH, ChatLinkRequest, ChatLinkResolution

router = APIRouter(tags=["expert-chats-links"])


@router.post(RESOLVE_LINK_PATH, response_model=ChatLinkResolution)
async def resolve_link(body: ChatLinkRequest) -> ChatLinkResolution:
    raise HTTPException(status_code=404, detail="Not Found")
