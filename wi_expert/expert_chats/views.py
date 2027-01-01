"""Read side of the chat API: the rows of the list, the detail and the
messages as the front sees them. Every list-like read is one query per kind
of data (chats with the people, the last message of each chat, the unread
counts, the Wi pin), never one per chat. Nothing here returns or logs a
phone number or message text beyond what the response carries."""
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from wi_common import credits
from wi_common.db.models import (
    ChatListPref,
    Expert,
    ExpertChat,
    ExpertChatMessage,
    ExpertConsultation,
    ExpertTwin,
    User,
)
from wi_common.utils.timezones import valid_timezone
from wi_expert.config import get_settings
from wi_expert.expert_calendar.join import JOIN_OPENS_BEFORE
from wi_expert.expert_chats import rules

# A question an expert card prepared (service.release_held): never shown to the expert.
HELD = "held"

from .access import Viewer, first_name_of
from .schemas import (
    Avatar,
    ChatDetail,
    ChatSummary,
    ExpertParty,
    LastMessage,
    Message,
    NeedsYouReason,
    Role,
    TodayConsultation,
    TwinBrief,
    TwinDetail,
    UserParty,
)

WI_ID = "wi"
WI_TITLE = "Wi"
# Until the agent's conversation is wired in the Wi row has no last message.
WI_PREVIEW = "Ask me anything"
NO_NAME_USER = "Wi user"
NO_NAME_EXPERT = "Wi expert"
PREVIEW_CHARS = 120
PAGE_SIZE = 50
# System lines about the twin's switches: the expert sees them, the user does
# not (D23: to the user, the twin is the expert).
USER_HIDDEN_TWIN_EVENTS = ("twin_paused", "twin_resumed")


def initials(name: str) -> str:
    """Two letters for a first and last name (first letter of each), one for a
    single name. "Wi user" reads "WU"."""
    words = name.split()
    if not words:
        return "?"
    letters = words[0][0] if len(words) == 1 else words[0][0] + words[-1][0]
    return letters.upper()


def avatar(url: str | None, name: str) -> Avatar:
    return Avatar(url=url, initials=initials(name))


def first_word(name: str | None) -> str | None:
    words = (name or "").split()
    return words[0] if words else None


EXPERT_BOOKED_PREVIEW = "Consultation booked"


def preview_of(body: str) -> str:
    """One line of a message: the markup of the twin's Markdown dropped,
    whitespace collapsed, cut with an ellipsis."""
    text = re.sub(r"[*`]|^#+\s*", "", body, flags=re.MULTILINE)
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= PREVIEW_CHARS else text[: PREVIEW_CHARS - 1].rstrip() + "…"


@dataclass
class _Row:
    """One chat with the two people and the twin, as one joined row."""
    chat: ExpertChat
    role: Role
    expert_name: str | None
    expert_first_name: str
    expert_headline: str | None
    expert_avatar_url: str | None
    user_name: str | None
    user_avatar_url: str | None
    twin_id: uuid.UUID
    twin_enabled: bool

    @property
    def expert_title(self) -> str:
        return self.expert_name or NO_NAME_EXPERT

    @property
    def user_title(self) -> str:
        return self.user_name or NO_NAME_USER

    @property
    def effective(self) -> bool:
        chat = self.chat
        return self.twin_enabled and chat.twin_enabled and chat.twin_turns < chat.twin_stop_at


async def _rows(session: AsyncSession, viewer: Viewer, chat_ids: list[uuid.UUID] | None) -> list[_Row]:
    expert_account = aliased(User)
    consulting = aliased(User)
    # A chat an expert card prepared stays out of both lists until the person
    # taps Chat or Book a consultation (owner, 2026-12-16: not in the left bar before),
    # which opens it and releases the question: only held messages so far means
    # nobody has started it yet. The person loading it by id (after
    # access.load_chat_for) still gets it; the expert never does.
    shown = exists().where(ExpertChatMessage.chat_id == ExpertChat.id, ExpertChatMessage.status != HELD)
    mine = ExpertChat.user_id == viewer.user_id
    if chat_ids is None:
        mine = and_(mine, shown)
    if viewer.expert_id is not None:
        mine = or_(mine, and_(ExpertChat.expert_id == viewer.expert_id, shown))
    query = (
        select(
            ExpertChat, Expert.first_name, Expert.last_name, Expert.avatar_url, Expert.profile["headline"].as_string(),
            expert_account.name, expert_account.avatar_url, consulting.name, consulting.avatar_url,
            ExpertTwin.id, ExpertTwin.enabled,
        )
        .join(Expert, Expert.id == ExpertChat.expert_id)
        .join(expert_account, expert_account.id == Expert.user_id)
        .join(consulting, consulting.id == ExpertChat.user_id)
        .join(ExpertTwin, ExpertTwin.id == ExpertChat.twin_id)
        .where(mine)
        # The chats may already sit in the session, changed by a write of this same request.
        .execution_options(populate_existing=True)
    )
    if chat_ids is not None:
        query = query.where(ExpertChat.id.in_(chat_ids))
    rows: list[_Row] = []
    for (chat, first, last, avatar_url, headline, account_name, account_avatar, user_name, user_avatar,
         twin_id, twin_enabled) in (await session.execute(query)).all():
        full = " ".join(part for part in (first, last) if part) or account_name
        rows.append(_Row(
            chat=chat, role="user" if chat.user_id == viewer.user_id else "expert",
            expert_name=full, expert_first_name=first_name_of(first, account_name), expert_headline=headline,
            expert_avatar_url=avatar_url or account_avatar, user_name=user_name, user_avatar_url=user_avatar,
            twin_id=twin_id, twin_enabled=twin_enabled,
        ))
    return rows


async def _last_messages(session: AsyncSession, chat_ids: list[uuid.UUID]) -> dict[uuid.UUID, ExpertChatMessage]:
    """The newest text-like message of each chat (system lines and spinners are
    not the "last message", except "Consultation booked": see
    actions.counts_as_last, keep both in step): the max seq per chat joined back to
    its row, one query that uses the (chat_id, seq) index."""
    m = ExpertChatMessage
    newest = (
        select(m.chat_id, func.max(m.seq).label("seq"))
        .where(m.chat_id.in_(chat_ids), or_(m.kind != "system", m.meta["event"].astext == "booked"),
               m.status.notin_(("pending", HELD)))
        .group_by(m.chat_id)
        .subquery()
    )
    query = select(m).join(newest, and_(m.chat_id == newest.c.chat_id, m.seq == newest.c.seq))
    return {message.chat_id: message for message in (await session.execute(query)).scalars()}


async def _latest_twin_messages(session: AsyncSession,
                                chat_ids: list[uuid.UUID]) -> dict[uuid.UUID, ExpertChatMessage]:
    """The newest finished twin message of each chat (for `cannot_answer`)."""
    m = ExpertChatMessage
    query = (
        select(m)
        .where(m.chat_id.in_(chat_ids), m.sender == "twin", m.kind == "text", m.status == "done")
        .order_by(m.chat_id, m.seq.desc())
        .ext(distinct_on(m.chat_id))
    )
    return {message.chat_id: message for message in (await session.execute(query)).scalars()}


async def _latest_booked_messages(session: AsyncSession,
                                  chat_ids: list[uuid.UUID]) -> dict[uuid.UUID, ExpertChatMessage]:
    """The newest "Consultation booked" line of each chat."""
    m = ExpertChatMessage
    query = (
        select(m)
        .where(m.chat_id.in_(chat_ids), m.kind == "system", m.meta["event"].astext == "booked")
        .order_by(m.chat_id, m.seq.desc())
        .ext(distinct_on(m.chat_id))
    )
    return {message.chat_id: message for message in (await session.execute(query)).scalars()}


async def _consultation_needs(
    session: AsyncSession, expert_id: uuid.UUID, chat_ids: list[uuid.UUID], now: datetime,
) -> tuple[dict[uuid.UUID, ExpertConsultation], dict[uuid.UUID, ExpertConsultation]]:
    """The booked consultations behind "Starting soon" and "New booking to
    check", one per chat: the earliest starting soon, the earliest unseen
    future one."""
    if not chat_ids:
        return {}, {}
    rows = (await session.execute(
        select(ExpertConsultation).where(
            ExpertConsultation.expert_id == expert_id,
            ExpertConsultation.status == "booked",
            ExpertConsultation.ends_at > now,
            ExpertConsultation.chat_id.in_(chat_ids),
        ).order_by(ExpertConsultation.starts_at)
    )).scalars()
    starting: dict[uuid.UUID, ExpertConsultation] = {}
    unseen: dict[uuid.UUID, ExpertConsultation] = {}
    for consultation in rows:
        if consultation.chat_id is None:
            continue
        if consultation.starts_at - JOIN_OPENS_BEFORE <= now < consultation.ends_at:
            starting.setdefault(consultation.chat_id, consultation)
        if consultation.seen_by_expert_at is None and consultation.starts_at > now:
            unseen.setdefault(consultation.chat_id, consultation)
    return starting, unseen


def _needs_you(  # noqa: PLR0913 - the row and the four possible reasons; one call site
        row: _Row, unread: int, twin_last: ExpertChatMessage | None,
        booked_last: ExpertChatMessage | None,
        starting_soon: ExpertConsultation | None, unseen_booking: ExpertConsultation | None,
        *, calendar: bool,
) -> tuple[bool, NeedsYouReason | None, str | None]:
    """The Home rule of §8: the first reason that applies to the expert's row.
    Reading (or writing, see actions.mark_read_expert) moves the watermark and
    turns it off. With the calendar flag, "Starting soon" goes first and the
    booking reasons read the consultation table."""
    mark = row.chat.expert_read_at

    def unread_by_expert(at: datetime) -> bool:
        return mark is None or mark < at

    if calendar and starting_soon is not None:
        return True, "starting_soon", str(starting_soon.id)
    if (twin_last is not None and (twin_last.meta or {}).get("cannot_answer") is True
            and unread_by_expert(twin_last.created_at)):
        return True, "twin_cannot_answer", None
    if unread > 0 and not row.effective:
        return True, "unread_twin_paused", None
    if calendar:
        if unseen_booking is not None:
            return True, "booking_unconfirmed", str(unseen_booking.id)
        return False, None, None
    if booked_last is not None and unread_by_expert(booked_last.created_at):
        return True, "booking_unconfirmed", None
    return False, None, None


async def unread_counts(session: AsyncSession, viewer: Viewer, chat_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """Unread messages per chat for the viewer, in SQL (the same rule as
    rules.unread_for): as the user, finished messages of the twin or the
    expert after user_read_at; as the expert, the user's after expert_read_at."""
    c, m = ExpertChat, ExpertChatMessage
    as_user = c.user_id == viewer.user_id
    for_user = and_(as_user, m.sender.in_(("twin", "expert")), m.status == "done",
                    or_(c.user_read_at.is_(None), m.created_at > c.user_read_at))
    for_expert = and_(~as_user, m.sender == "user", m.status != HELD,
                      or_(c.expert_read_at.is_(None), m.created_at > c.expert_read_at))
    query = (
        select(m.chat_id, func.count())
        .join(c, c.id == m.chat_id)
        .where(m.chat_id.in_(chat_ids), or_(for_user, for_expert))
        .group_by(m.chat_id)
    )
    return {chat_id: count for chat_id, count in (await session.execute(query)).all()}


def _is_mine(role: Role, sender: str) -> bool:
    """My side of the conversation: as the user, my own messages; as the
    expert, the expert's and the twin's (the twin is "from my side")."""
    return sender == "user" if role == "user" else sender in ("expert", "twin")


def hidden_from_user(message: ExpertChatMessage) -> bool:
    """A twin switch line (paused, resumed, replying personally): the expert
    sees it, the user does not (D23)."""
    return message.kind == "system" and (message.meta or {}).get("event") in USER_HIDDEN_TWIN_EVENTS


# The twin's own judgement of a reply: for the expert's side only (D23).
USER_HIDDEN_META = frozenset({"cannot_answer", "grounding"})


def message_out_meta(message: ExpertChatMessage, role: Role) -> dict[str, object]:
    meta = dict(message.meta or {})
    meta.pop("credit_error", None)
    if role != "user":
        meta.pop("credits", None)
    if role == "user":
        for key in USER_HIDDEN_META:
            meta.pop(key, None)
    return meta


def message_out(chat: ExpertChat, message: ExpertChatMessage, role: Role) -> Message:
    mine = _is_mine(role, message.sender)
    body = message.body
    code = (message.meta or {}).get("credit_error")
    if role == "user" and code:
        body = credits.CreditError(empty=code == "credits_exhausted", refusal=code if code in ("task_limit", "daily_budget") else "").detail["message"]
    return Message(
        id=str(message.id), seq=message.seq, sender=message.sender, kind=message.kind,  # type: ignore[arg-type]
        body=body, meta=message_out_meta(message, role), status=message.status,  # type: ignore[arg-type]
        created_at=message.created_at,
        ticks=rules.ticks_for(chat, message) if mine and message.status == "done" else None,
        mine=mine, client_id=message.client_id if mine else None,
    )


def _summary(row: _Row, last: ExpertChatMessage | None, unread: int, *, you_asked: bool,  # noqa: PLR0913
             needs_you: bool | None = None,
             needs_you_reason: NeedsYouReason | None = None,
             consultation_id: str | None = None) -> ChatSummary:
    chat = row.chat
    as_user = row.role == "user"
    last_out = None
    if last is not None:
        mine = _is_mine(row.role, last.sender)
        preview = preview_of(last.body)
        if not as_user and last.kind == "system" and (last.meta or {}).get("event") == "booked":
            # Its time is written in the user's zone (D40): the expert's list doesn't repeat it.
            preview = EXPERT_BOOKED_PREVIEW
        last_out = LastMessage(
            preview=preview, sender=last.sender,  # type: ignore[arg-type]
            at=last.created_at, ticks=rules.ticks_for(chat, last) if mine else None,
        )
    return ChatSummary(
        id=str(chat.id), kind="expert", role=row.role,
        title=row.expert_title if as_user else row.user_title,
        subtitle=row.expert_headline if as_user else None,
        avatar=avatar(row.expert_avatar_url, row.expert_title) if as_user
        else avatar(row.user_avatar_url, row.user_title),
        last_message=last_out, unread=unread,
        pinned_at=chat.user_pinned_at if as_user else chat.expert_pinned_at,
        twin=None if as_user else TwinBrief(enabled=chat.twin_enabled, global_enabled=row.twin_enabled,
                                            effective=row.effective),
        you_asked=you_asked, needs_you=needs_you, needs_you_reason=needs_you_reason,
        consultation_id=consultation_id,
    )


def _wi_summary(pinned_at: datetime | None) -> ChatSummary:
    """The agent's chat: not a row of expert_chats. Never an unread count."""
    return ChatSummary(
        id=WI_ID, kind="wi", role="user", title=WI_TITLE, subtitle=None,
        avatar=Avatar(url=None, initials="W"),
        last_message=LastMessage(preview=WI_PREVIEW, sender="wi", at=None, ticks=None),
        unread=0, pinned_at=pinned_at, twin=None, you_asked=False,
    )


def _order_key(summary: ChatSummary, last_at: datetime | None) -> tuple[int, float, float, str]:
    """Pinned first, the most recently pinned on top; then the newest last
    message on top. A chat with no message at all (the Wi row, for now) goes
    last among the unpinned. The id keeps ties stable."""
    if summary.pinned_at is not None:
        return (0, -summary.pinned_at.timestamp(), 0.0, summary.id)
    return (1, 0.0, -last_at.timestamp() if last_at is not None else float("inf"), summary.id)


async def load_summaries(
    session: AsyncSession, viewer: Viewer, *, chat_ids: list[uuid.UUID] | None = None, include_wi: bool = True,
) -> list[ChatSummary]:
    """My chats (as the user and, if I am an expert, as the expert), ordered
    as the list shows them; `chat_ids` restricts to some of them (chats that
    are not mine never come back). `include_wi` adds the agent's row."""
    return await _assemble(session, viewer, await _rows(session, viewer, chat_ids), include_wi)


async def _assemble(session: AsyncSession, viewer: Viewer, rows: list[_Row], include_wi: bool) -> list[ChatSummary]:
    ids = [row.chat.id for row in rows]
    last = await _last_messages(session, ids) if ids else {}
    unread = await unread_counts(session, viewer, ids) if ids else {}
    home = get_settings().app.expert_home_enabled or get_settings().app.expert_calendar_enabled
    calendar = get_settings().app.expert_calendar_enabled
    expert_ids = [row.chat.id for row in rows if row.role == "expert"] if home else []
    twin_last = await _latest_twin_messages(session, expert_ids) if expert_ids else {}
    booked_last = await _latest_booked_messages(session, expert_ids) if expert_ids and not calendar else {}
    starting_soon: dict[uuid.UUID, ExpertConsultation] = {}
    unseen_booking: dict[uuid.UUID, ExpertConsultation] = {}
    if expert_ids and calendar and viewer.expert_id is not None:
        starting_soon, unseen_booking = await _consultation_needs(
            session, viewer.expert_id, expert_ids, datetime.now(UTC),
        )
    keyed: list[tuple[tuple[int, float, float, str], ChatSummary]] = []
    for row in rows:
        needs_you: bool | None = None
        needs_you_reason: NeedsYouReason | None = None
        consultation_id: str | None = None
        if home and row.role == "expert":
            needs_you, needs_you_reason, consultation_id = _needs_you(
                row, unread.get(row.chat.id, 0), twin_last.get(row.chat.id), booked_last.get(row.chat.id),
                starting_soon.get(row.chat.id), unseen_booking.get(row.chat.id), calendar=calendar,
            )
        summary = _summary(row, last.get(row.chat.id), unread.get(row.chat.id, 0),
                           you_asked=row.role == "user" and viewer.is_expert,
                           needs_you=needs_you, needs_you_reason=needs_you_reason,
                           consultation_id=consultation_id)
        keyed.append((_order_key(summary, row.chat.last_message_at), summary))
    if include_wi:
        pinned_at = (await session.execute(
            select(ChatListPref.wi_pinned_at).where(ChatListPref.user_id == viewer.user_id)
        )).scalar_one_or_none()
        wi = _wi_summary(pinned_at)
        keyed.append((_order_key(wi, None), wi))
    keyed.sort(key=lambda pair: pair[0])
    return [summary for _, summary in keyed]


async def load_messages(
    session: AsyncSession, chat: ExpertChat, role: Role, *, before_seq: int | None, limit: int = PAGE_SIZE,
) -> tuple[list[Message], bool]:
    """A page of the chat as `role` sees it, oldest first, ending right before
    `before_seq` (the newest page if None). The bool: there are older messages."""
    limit = max(1, min(limit, PAGE_SIZE))
    m = ExpertChatMessage
    query = select(m).where(m.chat_id == chat.id).order_by(m.seq.desc()).limit(limit + 1)
    if role == "user":
        # Filter in SQL so the page size and `has_more` count only what the
        # user sees; the seq gaps this leaves are fine (the front pages by seq).
        query = query.where(or_(
            m.kind != "system",
            m.meta["event"].astext.is_(None),
            m.meta["event"].astext.notin_(USER_HIDDEN_TWIN_EVENTS),
        ))
    if role == "expert":
        query = query.where(m.status != HELD)              # a card's question until the person opens the chat
    if before_seq is not None:
        query = query.where(m.seq < before_seq)
    found = list((await session.execute(query)).scalars())
    has_more = len(found) > limit
    page = list(reversed(found[:limit]))
    return [message_out(chat, message, role) for message in page], has_more


async def load_detail(session: AsyncSession, viewer: Viewer, chat_id: uuid.UUID) -> ChatDetail:
    """The detail of a chat the caller already proved to be a member of."""
    rows = await _rows(session, viewer, [chat_id])
    [row] = rows
    [summary] = await _assemble(session, viewer, rows, include_wi=False)
    chat = row.chat
    messages, has_more = await load_messages(session, chat, row.role, before_seq=None)
    return ChatDetail(
        chat=summary,
        expert=ExpertParty(
            first_name=row.expert_first_name, name=row.expert_title, headline=row.expert_headline,
            avatar=avatar(row.expert_avatar_url, row.expert_title),
        ),
        user=UserParty(
            first_name=first_word(row.user_name),
            name=row.user_name, avatar=avatar(row.user_avatar_url, row.user_title),
        ),
        twin=TwinDetail(id=str(row.twin_id), enabled=row.twin_enabled, chat_enabled=chat.twin_enabled,
                        turns=chat.twin_turns, effective=row.effective),
        messages=messages, has_more=has_more,
    )


async def today_consultations(session: AsyncSession, viewer: Viewer) -> list[TodayConsultation]:
    """The booked consultations that fall today in the expert's zone, earliest first.

    Each chat counts once: its newest booking wins. The `starts_at` of the line
    is the moment the user picked (an ISO string with its zone); it comes back
    converted to the expert's zone for the Home row.
    """
    if viewer.expert_id is None:
        return []
    zone_name = (await session.execute(
        select(User.timezone).join(Expert, Expert.user_id == User.id).where(Expert.id == viewer.expert_id)
    )).scalar_one_or_none()
    zone = ZoneInfo(zone_name if zone_name and valid_timezone(zone_name) else "UTC")
    today = datetime.now(zone).date()
    m, c = ExpertChatMessage, ExpertChat
    rows = (await session.execute(
        select(m, c, User.name, User.avatar_url)
        .join(c, c.id == m.chat_id)
        .join(User, User.id == c.user_id)
        .where(c.expert_id == viewer.expert_id, m.kind == "system", m.meta["event"].astext == "booked")
        .order_by(m.created_at.desc())
    )).all()
    found: list[TodayConsultation] = []
    seen: set[uuid.UUID] = set()
    for message, chat, name, avatar_url in rows:
        if chat.id in seen:
            continue
        seen.add(chat.id)  # the newest booking of this chat is the one that counts
        meta = message.meta or {}
        raw = meta.get("starts_at")
        if not isinstance(raw, str):
            continue
        try:
            starts = datetime.fromisoformat(raw)
        except ValueError:
            continue
        if starts.tzinfo is None:
            starts = starts.replace(tzinfo=UTC)
        local = starts.astimezone(zone)
        if local.date() != today:
            continue
        duration = meta.get("duration")
        title = name or NO_NAME_USER
        found.append(TodayConsultation(
            chat_id=str(chat.id), title=title, avatar=avatar(avatar_url, title),
            starts_at=local, duration_minutes=duration if isinstance(duration, int) else None,
        ))
    found.sort(key=lambda item: item.starts_at)
    return found
