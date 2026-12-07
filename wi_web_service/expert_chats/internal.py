"""Our team's side of the chats (X-Service-Token), behind EXPERT_CHATS_ENABLED.

    POST /internal/expert-chats/open   open a chat between a user and an expert we pick by hand

Until the engine exists we choose the expert ourselves (user-to-experts R15).
The user comes as `user_id` or as `user_phone` (every digit must match, see
find_user_by_phone). The short link is added in E03.
"""
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator

from wi_common.db.session import db_manager
from wi_common.security.service_auth import require_service_token
from wi_common.utils.phone import find_user_by_phone
from wi_web_service.expert_onboarding.router import fail

from . import service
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
            chat = await service.open_chat(session, user_id, body.expert_id, body.question,
                                           expertise_id=body.expertise_id, topic=body.topic)
        except service.OpenChatError as error:
            fail(error.status, error.code)
        return OpenChatOut(chat_id=chat.id)
