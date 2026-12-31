"""Write side of the chat API: delivered and read marks, sending,
pins and the twin switches. Callers own the session and its transaction; the
messages these functions create come back so the router can run the
`on_message_saved` hook once the transaction has committed. Never log message
text.
"""
import uuid
from dataclasses import dataclass

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import attributes

from wi_common.db.models import ChatListPref, Expert, ExpertChat, ExpertChatMessage, ExpertTwin, User
from wi_expert.expert_onboarding.router import fail

from . import rules
from .access import ChatAccess, Viewer, first_name_of, parse_chat_id
from .service import get_or_create_twin

BODY_MAX_CHARS = 4000
CLIENT_ID_MAX_CHARS = 64
PIN_IDS_MAX = 200
WI_ID = "wi"


# ---------------------------------------------------------------- messages

async def save_messages(session: AsyncSession, messages: list[ExpertChatMessage]) -> None:
    """Insert the messages and load what the database filled in (`seq`,
    `created_at`) with one query, so they can be read outside the session
    without a lazy load."""
    session.add_all(messages)
    await session.flush()
    rows = (await session.execute(
        select(ExpertChatMessage.id, ExpertChatMessage.seq, ExpertChatMessage.created_at)
        .where(ExpertChatMessage.id.in_([m.id for m in messages]))
    )).all()
    by_id = {row.id: row for row in rows}
    for message in messages:
        attributes.set_committed_value(message, "seq", by_id[message.id].seq)
        attributes.set_committed_value(message, "created_at", by_id[message.id].created_at)


def new_message(  # noqa: PLR0913 - keyword-only fields of one row
    chat_id: uuid.UUID, *, sender: str, kind: str, body: str, client_id: str | None = None,
    meta: dict[str, object] | None = None, status: str = "done",
) -> ExpertChatMessage:
    # clock_timestamp() (not the transaction's now()): the instant it is written, so
    # created_at follows seq even when the chat row had to be waited for.
    return ExpertChatMessage(id=uuid.uuid4(), chat_id=chat_id, sender=sender, kind=kind, body=body, status=status,
                             client_id=client_id, meta=meta, created_at=func.clock_timestamp())


def counts_as_last(message: ExpertChatMessage) -> bool:
    """A message that can be a chat's "last message" (list order and preview):
    anything but system lines, except the booked one, which is news."""
    return message.kind != "system" or (message.meta or {}).get("event") == "booked"


def touch(chat: ExpertChat, messages: list[ExpertChatMessage]) -> None:
    """The chat moves up the list for its newest real message. System lines
    (twin switches) don't move it; the "Consultation booked" line does."""
    for message in messages:
        if counts_as_last(message) and message.created_at > chat.last_message_at:
            chat.last_message_at = message.created_at


@dataclass
class SendResult:
    message: ExpertChatMessage
    # False: the same client_id had already been saved; nothing else happened.
    created: bool
    # Everything saved by this call (the message and, for the personal-reply case, its system line).
    saved: list[ExpertChatMessage]


def clean_body(raw: str) -> str:
    text = raw.strip()
    if not text or len(text) > BODY_MAX_CHARS:
        fail(422, "validation", field="body")
    return text


def clean_client_id(raw: str) -> str:
    client_id = raw.strip()
    if not client_id or len(client_id) > CLIENT_ID_MAX_CHARS:
        fail(422, "validation", field="client_id")
    return client_id


def _twin_can_still_answer(chat: ExpertChat) -> bool:
    return chat.twin_turns < chat.twin_stop_at


def system_line(chat: ExpertChat, text: str, event: str, reason: str) -> ExpertChatMessage:
    return new_message(chat.id, sender="system", kind="system", body=text, meta={"event": event, "reason": reason})


async def send_message(session: AsyncSession, access: ChatAccess, body: str, client_id: str) -> SendResult:
    """Save a message of mine (`access` must come from load_chat_for(lock=True)).
    Idempotent per (chat, client_id): a repeat returns the saved message.

    When the expert writes and the twin was on in this
    chat, it turns off here and the chat gets "{Name} is replying personally".
    Writing also moves the expert's read mark (they have seen the chat), so the
    Home "needs you" of that row goes off.
    """
    chat = access.chat
    text, client_id = clean_body(body), clean_client_id(client_id)
    existing = (await session.execute(
        select(ExpertChatMessage).where(ExpertChatMessage.chat_id == chat.id, ExpertChatMessage.client_id == client_id)
    )).scalar_one_or_none()
    if existing is not None:
        return SendResult(existing, False, [])

    sender = "user" if access.role == "user" else "expert"
    if sender == "user" and rules.chat_closed_for_user(chat):
        # The twin gave its last message: the user books a consultation to continue (owner, 2026-12-30).
        fail(409, "book_a_call")
    message = new_message(chat.id, sender=sender, kind="text", body=text, client_id=client_id)
    saved = [message]
    # "On" is this chat's own switch; a twin that already ran out of messages here has nothing to hand over.
    # The expert writing in a chat the twin closed opens it again (rules.chat_closed_for_user).
    if access.role == "expert" and chat.twin_enabled and (_twin_can_still_answer(chat) or rules.chat_closed_for_user(chat)):
        chat.twin_enabled = False
        saved.append(system_line(chat, f"{access.expert_first_name} is replying personally",
                                  "twin_paused", "expert_replied"))
    await save_messages(session, saved)
    touch(chat, saved)
    if access.role == "expert":
        newest = max(saved_message.created_at for saved_message in saved)
        await session.execute(
            update(ExpertChat).where(ExpertChat.id == chat.id).values(
                expert_read_at=func.greatest(ExpertChat.expert_read_at, newest),
                expert_delivered_at=func.greatest(ExpertChat.expert_delivered_at, newest),
            ).execution_options(synchronize_session=False)
        )
    await session.flush()
    return SendResult(message, True, saved)


# ---------------------------------------------------------------- delivered and read

async def mark_delivered(session: AsyncSession, viewer: Viewer, chat_ids: list[uuid.UUID] | None = None) -> list[uuid.UUID]:
    """Everything that reached my chats up to now has been delivered to me
    (I asked for the list or the chat). Moves my side's `*_delivered_at` only
    where a newer message exists; returns the chats it moved (the realtime layer tells the
    other side's ticks). Relies on `last_message_at` being the newest real message."""
    c = ExpertChat
    moved: list[uuid.UUID] = []
    sides = [(c.user_id == viewer.user_id, c.user_delivered_at, "user_delivered_at")]
    if viewer.expert_id is not None:
        sides.append((c.expert_id == viewer.expert_id, c.expert_delivered_at, "expert_delivered_at"))
    for mine, mark, column in sides:
        query = (
            update(c).where(mine, or_(mark.is_(None), mark < c.last_message_at))
            .values({column: func.now()}).returning(c.id)
            .execution_options(synchronize_session=False)
        )
        if chat_ids is not None:
            query = query.where(c.id.in_(chat_ids))
        moved.extend((await session.execute(query)).scalars())
    return moved


async def mark_read(session: AsyncSession, access: ChatAccess, through_seq: int) -> None:
    """I have read this chat up to message `through_seq` (any seq: the newest
    message at or before it counts). The mark only moves forward, even when
    two requests race (GREATEST in SQL), and reading implies delivered."""
    c = ExpertChat
    m = ExpertChatMessage
    upto = (await session.execute(
        select(func.max(m.created_at)).where(m.chat_id == access.chat.id, m.seq <= through_seq)
    )).scalar_one()
    if upto is None:
        return
    read, delivered = (("user_read_at", "user_delivered_at") if access.role == "user"
                       else ("expert_read_at", "expert_delivered_at"))
    await session.execute(
        update(c).where(c.id == access.chat.id)
        .values({read: func.greatest(getattr(c, read), upto), delivered: func.greatest(getattr(c, delivered), upto)})
        .execution_options(synchronize_session=False)
    )


# ---------------------------------------------------------------- pins

async def set_pins(session: AsyncSession, viewer: Viewer, ids: list[str], pinned: bool) -> None:
    """Pin or unpin my own chats ("wi" is the agent's). One id that is not
    mine (or does not exist) refuses the whole request with 404 and changes
    nothing. Pinning a pinned chat keeps its first pin date."""
    if not ids or len(ids) > PIN_IDS_MAX:
        fail(422, "validation", field="ids")
    wi = WI_ID in ids
    wanted = {parse_chat_id(raw) for raw in ids if raw != WI_ID}
    c = ExpertChat
    mine = c.user_id == viewer.user_id
    if viewer.expert_id is not None:
        mine = or_(mine, c.expert_id == viewer.expert_id)
    found = (await session.execute(select(c.id, c.user_id).where(c.id.in_(wanted), mine))).all() if wanted else []
    if len(found) != len(wanted):
        fail(404, "chat_not_found")
    as_user = [chat_id for chat_id, user_id in found if user_id == viewer.user_id]
    as_expert = [chat_id for chat_id, user_id in found if user_id != viewer.user_id]
    for chat_ids, column in ((as_user, "user_pinned_at"), (as_expert, "expert_pinned_at")):
        if not chat_ids:
            continue
        query = update(c).where(c.id.in_(chat_ids)).execution_options(synchronize_session=False)
        if pinned:
            query = query.where(getattr(c, column).is_(None)).values({column: func.now()})
        else:
            query = query.where(getattr(c, column).is_not(None)).values({column: None})
        await session.execute(query)
    if wi:
        upsert = pg_insert(ChatListPref).values(user_id=viewer.user_id, wi_pinned_at=func.now() if pinned else None)
        keep_first = func.coalesce(ChatListPref.wi_pinned_at, upsert.excluded.wi_pinned_at)
        await session.execute(upsert.on_conflict_do_update(
            index_elements=[ChatListPref.user_id],
            set_={"wi_pinned_at": keep_first if pinned else None},
        ))


# ---------------------------------------------------------------- the twin switches

async def expert_first_name(session: AsyncSession, expert_id: uuid.UUID) -> str:
    row = (await session.execute(
        select(Expert.first_name, User.name).join(User, User.id == Expert.user_id).where(Expert.id == expert_id)
    )).one()
    return first_name_of(row.first_name, row.name)


async def set_chat_twin(session: AsyncSession, access: ChatAccess, enabled: bool) -> list[ExpertChatMessage]:
    """The header toggle: only this chat's switch. Only the chat's expert
    (the caller checks the role). No change, no message. The system line
    ("{Name} paused / resumed the AI twin") is written when the twin's real
    behaviour changes: the global switch is on and the twin still has
    messages left here. `access` comes from load_chat_for(lock=True)."""
    chat = access.chat
    if chat.twin_enabled == enabled:
        return []
    chat.twin_enabled = enabled
    await session.flush()
    twin = await session.get(ExpertTwin, chat.twin_id)
    if twin is None or not twin.enabled or not _twin_can_still_answer(chat):
        return []
    line = system_line(
        chat, f"{access.expert_first_name} {'resumed' if enabled else 'paused'} the AI twin",
        "twin_resumed" if enabled else "twin_paused", "toggle",
    )
    await save_messages(session, [line])
    await session.flush()
    return [line]


@dataclass
class GlobalTwinResult:
    twin: ExpertTwin
    # Chats whose own switch or whose effective state changed.
    changed: list[ExpertChat]
    # The system lines written, with the chat each belongs to.
    saved: list[tuple[ExpertChat, ExpertChatMessage]]


async def set_global_twin(session: AsyncSession, viewer: Viewer, enabled: bool) -> GlobalTwinResult:
    """The pause for the whole expert. Turning it ON
    also turns on the switch of every chat, so "activate everything" does what
    it says; turning it OFF leaves the chat switches as they are (the twin
    keeps its place when it comes back). New chats follow the global switch.
    Each chat where the twin's behaviour changed (and still has messages
    left) gets a system line."""
    if viewer.expert_id is None:
        fail(404, "no_expert")
    twin = await get_or_create_twin(session, viewer.expert_id)
    await session.execute(
        select(ExpertTwin.id).where(ExpertTwin.id == twin.id).with_for_update().execution_options(populate_existing=True)
    )
    chats = list((await session.execute(
        select(ExpertChat).where(ExpertChat.expert_id == viewer.expert_id).order_by(ExpertChat.id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalars())
    first_name = await expert_first_name(session, viewer.expert_id)
    was_enabled = twin.enabled
    twin.enabled = enabled
    changed: list[ExpertChat] = []
    lines: list[tuple[ExpertChat, ExpertChatMessage]] = []
    for chat in chats:
        before = was_enabled and chat.twin_enabled
        flag_before = chat.twin_enabled
        if enabled:
            chat.twin_enabled = True
        after = enabled and chat.twin_enabled
        if before != after or flag_before != chat.twin_enabled:
            changed.append(chat)
        if before != after and _twin_can_still_answer(chat):
            lines.append((chat, system_line(
                chat, f"{first_name} {'resumed' if after else 'paused'} the AI twin",
                "twin_resumed" if after else "twin_paused", "global",
            )))
    if lines:
        await save_messages(session, [line for _, line in lines])
    await session.flush()
    return GlobalTwinResult(twin, changed, lines)


async def current_twin(session: AsyncSession, viewer: Viewer) -> ExpertTwin | None:
    if viewer.expert_id is None:
        return None
    return (await session.execute(select(ExpertTwin).where(ExpertTwin.expert_id == viewer.expert_id))).scalar_one_or_none()
