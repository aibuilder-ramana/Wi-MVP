"""The experts a signed-in user can start a chat with, from the user app
(wi_web_service/user_front: the Experts menu and /expert-chat).

    GET  /api/experts                      the experts, each with this user's chat if one is open
    POST /api/experts/{expert_id}/chats    open (or reuse) the chat with a first question
                                           (any finished expert: their public page starts chats too)

Which experts are listed in the Experts menu is EXPERT_DIRECTORY_IDS (expert
ids, comma-separated). Proactive matching has its own all-experts candidate
query. Everything after the first question is the real chat (/api/chats/...):
stored messages, the expert's twin answering, the expert seeing the thread,
and booking through the consultation flow.
Behind EXPERT_CHATS_ENABLED like the rest of the chats. Never log the question.
"""
import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from wi_common.db.models import Expert, ExpertChat, User
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_onboarding.router import fail

from ..auth import CurrentUser
from . import hooks, service
from .deps import require_chats_enabled
from .expert_profile import profile_of
from .schemas import ExpertProfileOut

router = APIRouter(tags=["expert-directory"], dependencies=[Depends(require_chats_enabled)])


class DirectoryExpert(BaseModel):
    id: str
    profile: ExpertProfileOut
    chat_id: str | None


class DirectoryOut(BaseModel):
    experts: list[DirectoryExpert]


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=service.QUESTION_MAX_CHARS)


class StartOut(BaseModel):
    chat_id: str


def directory_ids() -> list[uuid.UUID]:
    """EXPERT_DIRECTORY_IDS, in order; an id that isn't a UUID is skipped."""
    ids: list[uuid.UUID] = []
    for raw in get_settings().app.expert_directory_ids.split(","):
        try:
            ids.append(uuid.UUID(raw.strip()))
        except ValueError:
            continue
    return ids


def _listable(expert: Expert | None) -> bool:
    return expert is not None and expert.lifecycle != "onboarding" and expert.blocked_reason is None


@router.get("/api/experts", response_model=DirectoryOut)
async def list_experts(user: User = CurrentUser) -> DirectoryOut:
    ids = directory_ids()
    out: list[DirectoryExpert] = []
    async with db_manager.session() as session:
        chats = {
            chat.expert_id: chat.id
            for chat in (await session.execute(
                select(ExpertChat).where(ExpertChat.user_id == user.id, ExpertChat.expert_id.in_(ids))
            )).scalars()
        } if ids else {}
        for expert_id in ids:
            expert = await session.get(Expert, expert_id)
            if expert is None or not _listable(expert) or expert.user_id == user.id:
                continue
            chat_id = chats.get(expert_id)
            out.append(DirectoryExpert(id=str(expert_id), profile=await profile_of(session, expert),
                                       chat_id=str(chat_id) if chat_id else None))
    return DirectoryOut(experts=out)


@router.post("/api/experts/{expert_id}/chats", response_model=StartOut)
async def start_chat(expert_id: str, body: StartIn, user: User = CurrentUser) -> StartOut:
    """The user's first question opens the chat (or joins theirs with this
    expert); the twin's first reply starts when the user lands in it
    (POST /api/chats/{id}/arrive). Any expert with a public page (owner,
    2026-12-17: the page's Chat and Book a call); the list only decides whom Wi
    shows. The service refuses an unfinished, blocked or own expert."""
    try:
        expert_uuid = uuid.UUID(expert_id)
    except ValueError:
        fail(404, "expert_not_found")
    async with db_manager.session() as session:
        try:
            opened = await service.open_chat_with_message(session, user.id, expert_uuid, body.question)
        except service.OpenChatError as error:
            fail(error.status, error.code)
        chat = opened.chat
        out = StartOut(chat_id=str(chat.id))
    if opened.followed_up:
        # A question in a chat whose first reply already started: answered like any message.
        await hooks.notify_saved(chat, [opened.message])
    return out
