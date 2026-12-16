"""Who may see a chat, and as what. A chat belongs to two people: the user who
consults and the user behind the expert. Anybody else gets a 404 (never a 403,
so a chat id does not confirm it exists)."""
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from wi_common.db.models import Expert, ExpertChat, ExpertChatMessage, User
from wi_expert.expert_onboarding.router import fail

from .schemas import Role


@dataclass(frozen=True)
class Viewer:
    """The signed-in user and, if they are an expert, their expert row."""
    user_id: uuid.UUID
    expert_id: uuid.UUID | None
    # "registered", "silver"...; None when there is no expert row.
    lifecycle: str | None

    @property
    def is_expert(self) -> bool:
        return self.lifecycle is not None and self.lifecycle != "onboarding"


async def load_viewer(session: AsyncSession, user: User) -> Viewer:
    return await load_viewer_by_id(session, user.id)


async def load_viewer_by_id(session: AsyncSession, user_id: uuid.UUID) -> Viewer:
    row = (await session.execute(select(Expert.id, Expert.lifecycle).where(Expert.user_id == user_id))).first()
    if row is None:
        return Viewer(user_id, None, None)
    return Viewer(user_id, row.id, row.lifecycle)


@dataclass(frozen=True)
class ChatAccess:
    chat: ExpertChat
    role: Role
    # The expert's first name, for the system messages ("{Name} paused the AI twin").
    expert_first_name: str
    # The account behind the expert: the chat's other member when I am its user.
    expert_user_id: uuid.UUID

    @property
    def other_user_id(self) -> uuid.UUID:
        return self.expert_user_id if self.role == "user" else self.chat.user_id


def parse_chat_id(raw: str) -> uuid.UUID:
    """A path id that is not a UUID can't be a chat of anybody: 404."""
    try:
        return uuid.UUID(raw)
    except ValueError:
        fail(404, "chat_not_found")


def first_name_of(first_name: str | None, account_name: str | None) -> str:
    """The expert's first name; their account's name, then a plain word, when unset."""
    for candidate in (first_name, (account_name or "").split(" ")[0] if account_name else None):
        if candidate and candidate.strip():
            return candidate.strip()
    return "The expert"


async def _shown_to_expert(session: AsyncSession, chat_id: uuid.UUID) -> bool:
    """The chat has something besides a held question (service.release_held)."""
    m = ExpertChatMessage
    found = await session.scalar(select(m.id).where(m.chat_id == chat_id, m.status != "held").limit(1))
    return found is not None


async def load_chat_for(session: AsyncSession, user: User, chat_id: uuid.UUID, *, lock: bool = False) -> ChatAccess:
    """The chat and my role in it. 404 `chat_not_found` if it does not exist
    or I am neither its user nor the user of its expert. `lock`: SELECT ...
    FOR UPDATE on the chat row, for the writes that must not interleave
    (sending, the twin switches)."""
    expert_account = aliased(User)
    query = (
        select(ExpertChat, Expert.user_id, Expert.first_name, expert_account.name)
        .join(Expert, Expert.id == ExpertChat.expert_id)
        .join(expert_account, expert_account.id == Expert.user_id)
        .where(ExpertChat.id == chat_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=ExpertChat)
    row = (await session.execute(query)).first()
    if row is None:
        fail(404, "chat_not_found")
    chat, expert_user_id, first_name, account_name = row
    if chat.user_id == user.id:
        role: Role = "user"
    elif expert_user_id == user.id and await _shown_to_expert(session, chat.id):
        role = "expert"
    else:
        # Not mine - or, for the expert, a chat an expert card prepared that the
        # person hasn't opened yet (only held messages): it doesn't exist for them.
        fail(404, "chat_not_found")
    return ChatAccess(chat, role, first_name_of(first_name, account_name), expert_user_id)
