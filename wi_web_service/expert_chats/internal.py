"""Our team's side of the chats (X-Service-Token), behind EXPERT_CHATS_ENABLED.

    POST /internal/expert-chats/open        open a chat between a user and an expert we pick by hand
    POST /internal/expert-chats/{id}/link   a new short link into a chat, for its user or its expert

Until the engine exists we choose the expert ourselves (user-to-experts R15).
The user comes as `user_id` or as `user_phone` (every digit must match, see
find_user_by_phone). Both answers carry a short link (`url`, see links.py):
whoever holds it is signed in as that user for EXPERT_CHAT_LINK_TTL_HOURS, so
it is handed only to that person and never logged.
"""
import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator

from wi_common.db.models import Expert, ExpertChat, User, UserStatus
from wi_common.db.session import db_manager
from wi_common.security.service_auth import require_service_token
from wi_common.utils.phone import find_user_by_phone
from wi_web_service.expert_onboarding.router import fail

from . import hooks, service
from .deps import require_chats_enabled

router = APIRouter(tags=["expert-chats-internal"],
                   dependencies=[Depends(require_chats_enabled), Depends(require_service_token)])


class OpenChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID | None = None
    user_phone: str | None = Field(default=None, max_length=32)
    expert_id: uuid.UUID
    expertise_id: str | None = Field(default=None, max_length=64)
    question: str = Field(max_length=service.QUESTION_MAX_CHARS)
    topic: str | None = Field(default=None, max_length=service.TOPIC_MAX_CHARS)

    @model_validator(mode="after")
    def _one_user(self) -> "OpenChatIn":
        if (self.user_id is None) == (self.user_phone is None):
            raise ValueError("send exactly one of user_id or user_phone")
        return self


class OpenChatOut(BaseModel):
    chat_id: uuid.UUID
    url: str


@router.post("/internal/expert-chats/open", response_model=OpenChatOut)
async def open_chat(body: OpenChatIn) -> OpenChatOut:
    async with db_manager.session() as session:
        user_id = body.user_id
        if user_id is None:
            user = await find_user_by_phone(session, body.user_phone or "")
            if user is None:
                fail(404, "user_not_found")
            user_id = user.id
        try:
            opened = await service.open_chat_with_message(session, user_id, body.expert_id, body.question,
                                                          expertise_id=body.expertise_id, topic=body.topic)
        except service.OpenChatError as error:
            fail(error.status, error.code)
        chat = opened.chat
        url = await service.create_chat_link(session, user_id, chat.id)
        out = OpenChatOut(chat_id=chat.id, url=url)
    if opened.followed_up:
        # A new question in a chat whose first reply already started (E08): the same path as a
        # message sent in the app (both sides see it; the twin answers if it is effective).
        await hooks.notify_saved(chat, [opened.message])
    return out


class ChatLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    # "user": the person who asked; "expert": the expert's own user account.
    for_: Literal["user", "expert"] = Field(alias="for")


class ChatLinkOut(BaseModel):
    url: str


@router.post("/internal/expert-chats/{chat_id}/link", response_model=ChatLinkOut)
async def create_link(chat_id: uuid.UUID, body: ChatLinkIn) -> ChatLinkOut:
    async with db_manager.session() as session:
        chat = await session.get(ExpertChat, chat_id)
        if chat is None:
            fail(404, "chat_not_found")
        user_id = chat.user_id
        if body.for_ == "expert":
            expert = await session.get(Expert, chat.expert_id)
            if expert is None:
                fail(404, "expert_not_found")
            user_id = expert.user_id
        user = await session.get(User, user_id)
        if user is None or user.status != UserStatus.ACTIVE:
            fail(404, "user_not_found")
        return ChatLinkOut(url=await service.create_chat_link(session, user_id, chat.id))
