"""/api/chats: the chats of the signed-in user, as a user and, for an expert,
as the expert.
Behind EXPERT_CHATS_ENABLED: off, every route is a 404.

    GET  /api/chats/me                          who I am, for the footer
    GET  /api/chats                             the list (plus the Wi row)
    POST /api/chats/pin                         pin / unpin chats ("wi" included)
    POST /api/chats/twin                        the expert's global twin switch
    GET  /api/chats/events                      the real-time stream (SSE)
    GET  /api/chats/{id}                        the chat and its newest messages
    GET  /api/chats/{id}/messages               older messages
    POST /api/chats/{id}/messages               send (idempotent by client_id)
    POST /api/chats/{id}/read                   read up to a message
    POST /api/chats/{id}/twin                   this chat's twin switch (the expert)
    POST /api/chats/{id}/typing                 "is typing" to the other side
    POST /api/chats/{id}/arrive                 the user's first arrival: the twin's first reply
    GET  /api/chats/{id}/expert                 the expert's public profile and consultations
    GET  /api/chats/{id}/consultations/{consultation_id}/join
                                                the Meet room state, for the user or the expert
    POST /api/chats/{id}/consultation           start the simulated consultation
    POST /api/chats/{id}/slots/{message_id}     pick one of the three times

The user always comes from the session. A chat that is not mine, or does not
exist, is a 404 `chat_not_found`. Routes with a fixed word (`me`, `pin`,
`twin`, `events`, later `wi/...`) are declared before `/{chat_id}`.
Every write publishes its real-time events (events.py) after the commit;
a failure to publish never fails the request. Never log message text.
"""
import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import ExpertChat, ExpertChatMessage, ExpertConsultation, User
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_calendar import google as google_calendar
from wi_expert.expert_calendar import jobs as booking_jobs
from wi_expert.expert_calendar import to_teach as to_teach_view
from wi_expert.expert_calendar.join import join_state
from wi_expert.expert_calendar.schemas import JoinOut
from wi_expert.expert_calendar.slots import Interval
from wi_expert.expert_onboarding.router import fail

from ..auth import CurrentUser
from . import actions, consultation, events, expert_profile, hooks, service, twin, views
from .access import ChatAccess, Viewer, load_chat_for, load_viewer, parse_chat_id
from .deps import require_chats_enabled
from .schemas import (
    ArriveOut,
    ChatDetail,
    ChatsOut,
    ChatSummary,
    ConsultationIn,
    ConsultationOut,
    ExpertProfileOut,
    MeOut,
    Message,
    MessagesPage,
    MeTwin,
    MeUser,
    PickIn,
    PickOut,
    PinIn,
    ReadIn,
    SendIn,
    TwinChatOut,
    TwinGlobalOut,
    TwinIn,
    TypingEvent,
    TypingIn,
)

logger = logging.getLogger("wi_expert.expert_chats")

router = APIRouter(prefix="/api/chats", tags=["expert-chats"], dependencies=[Depends(require_chats_enabled)])


async def _one_summary(session: AsyncSession, viewer: Viewer, chat_id: uuid.UUID) -> ChatSummary:
    [summary] = await views.load_summaries(session, viewer, chat_ids=[chat_id], include_wi=False)
    return summary


@router.get("/me", response_model=MeOut)
async def me(user: User = CurrentUser) -> MeOut:
    async with db_manager.session() as session:
        viewer = await load_viewer(session, user)
        twin = await actions.current_twin(session, viewer)
        to_teach = 0
        if (viewer.is_expert and viewer.expert_id is not None
                and get_settings().app.expert_twin_training_enabled
                and get_settings().app.expert_calendar_enabled):
            to_teach = await to_teach_view.count(session, viewer.expert_id)
    name = user.name
    return MeOut(
        user=MeUser(id=str(user.id), first_name=views.first_word(name), name=name,
                    avatar=views.avatar(user.avatar_url, name or views.NO_NAME_USER)),
        is_expert=viewer.is_expert,
        # Read-only: an expert whose first chat has not opened yet has no twin row (id null, on).
        twin=MeTwin(id=str(twin.id) if twin else None, enabled=twin.enabled if twin else True,
                    to_teach=to_teach)
        if viewer.is_expert else None,
    )


@router.get("", response_model=ChatsOut)
async def list_chats(user: User = CurrentUser) -> ChatsOut:
    async with db_manager.session() as session:
        viewer = await load_viewer(session, user)
        chats = await views.load_summaries(session, viewer)
        # With Calendar, "Today" lives in the Calendar tab; Home no longer sends it.
        today = (await views.today_consultations(session, viewer)
                 if (get_settings().app.expert_home_enabled
                     and not get_settings().app.expert_calendar_enabled and viewer.is_expert) else None)
        moved = await actions.mark_delivered(session, viewer)
    await events.safely("ticks", events.ticks_changed(moved))
    return ChatsOut(chats=chats, today=today)


@router.post("/pin", response_model=ChatsOut)
async def pin(body: PinIn, user: User = CurrentUser) -> ChatsOut:
    async with db_manager.session() as session:
        viewer = await load_viewer(session, user)
        await actions.set_pins(session, viewer, body.ids, body.pinned)
        wanted = set(body.ids)
        chats = [c for c in await views.load_summaries(session, viewer) if c.id in wanted]
    await events.safely("chat", events.chats_changed(user.id, chats))
    return ChatsOut(chats=chats)


@router.post("/twin", response_model=TwinGlobalOut)
async def set_global_twin(body: TwinIn, user: User = CurrentUser) -> TwinGlobalOut:
    async with db_manager.session() as session:
        viewer = await load_viewer(session, user)
        result = await actions.set_global_twin(session, viewer, body.enabled)
        changed_ids = [chat.id for chat in result.changed]
        chats = await views.load_summaries(session, viewer, chat_ids=changed_ids, include_wi=False) if changed_ids else []
        out = TwinGlobalOut(twin=MeTwin(id=str(result.twin.id), enabled=result.twin.enabled), chats=chats)
    await events.safely("chat", events.chats_changed(user.id, chats))
    for chat, message in result.saved:
        await hooks.notify_saved(chat, [message])
    return out


@router.get("/events", response_model=None)
async def stream_events(user: User = CurrentUser) -> events.EventStreamResponse:
    """The real-time stream of all my chats. At most
    events.MAX_STREAMS at once per user: the next one is a 429."""
    slot = await events.open_slot(user.id)
    if slot is None:
        fail(429, "too_many_streams")
    user_id = user.id
    return events.EventStreamResponse(
        events.stream(user_id, slot, on_connected=lambda: events.deliver_on_connect(user_id)))


async def _release(session: AsyncSession, access: ChatAccess) -> list[ExpertChatMessage]:
    """The person (never the expert) opening or writing in the chat sends the
    question an expert card held for it (service.release_held)."""
    return await service.release_held(session, access.chat) if access.role == "user" else []


async def _announce_released(chat: ExpertChat, released: list[ExpertChatMessage]) -> None:
    """After the commit. A chat the twin hasn't answered yet gets its first
    reply from the person's arrival (POST /arrive), so only the events go out;
    in a chat already going, the question is answered like any message."""
    if not released:
        return
    if chat.first_reply_at is None:
        for message in released:
            await events.safely("message", events.message_saved(chat.id, message), chat_id=str(chat.id))
    else:
        await hooks.notify_saved(chat, released)


@router.get("/{chat_id}", response_model=ChatDetail)
async def get_chat(chat_id: str, user: User = CurrentUser) -> ChatDetail:
    chat_uuid = parse_chat_id(chat_id)
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid)
        released = await _release(session, access)
        viewer = await load_viewer(session, user)
        moved = await actions.mark_delivered(session, viewer, [access.chat.id])
        # A twin bubble left spinning by a process that ended shows as failed.
        stale = await twin.fail_stale(session, chat_uuid)
        detail = await views.load_detail(session, viewer, chat_uuid)
    await events.safely("ticks", events.ticks_changed(moved))
    await _announce_released(access.chat, released)
    await hooks.notify_saved(access.chat, stale)
    return detail


@router.get("/{chat_id}/messages", response_model=MessagesPage)
async def get_messages(
    chat_id: str, before_seq: int | None = Query(default=None, ge=0), limit: int = Query(default=views.PAGE_SIZE, ge=1),
    user: User = CurrentUser,
) -> MessagesPage:
    chat_uuid = parse_chat_id(chat_id)
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid)
        messages, has_more = await views.load_messages(
            session, access.chat, access.role, before_seq=before_seq, limit=limit)
    return MessagesPage(messages=messages, has_more=has_more)


@router.post("/{chat_id}/messages", response_model=Message)
async def send_message(chat_id: str, body: SendIn, user: User = CurrentUser) -> Message:
    chat_uuid = parse_chat_id(chat_id)
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid, lock=True)
        released = await _release(session, access)
        result = await actions.send_message(session, access, body.body, body.client_id)
        out = views.message_out(access.chat, result.message, access.role)
    await _announce_released(access.chat, released)
    if result.created:
        await hooks.notify_saved(access.chat, result.saved)
    return out


@router.post("/{chat_id}/read", response_model=ChatSummary)
async def read(chat_id: str, body: ReadIn, user: User = CurrentUser) -> ChatSummary:
    chat_uuid = parse_chat_id(chat_id)
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid)
        await actions.mark_read(session, access, body.through_seq)
        summary = await _one_summary(session, await load_viewer(session, user), chat_uuid)
    await events.safely("ticks", events.ticks_changed([chat_uuid]))
    await events.safely("chat", events.chats_changed(user.id, [summary]))
    return summary


@router.post("/{chat_id}/twin", response_model=TwinChatOut)
async def set_chat_twin(chat_id: str, body: TwinIn, user: User = CurrentUser) -> TwinChatOut:
    chat_uuid = parse_chat_id(chat_id)
    async with db_manager.session() as session:
        access: ChatAccess = await load_chat_for(session, user, chat_uuid, lock=True)
        if access.role != "expert":
            fail(403, "not_the_expert")
        saved = await actions.set_chat_twin(session, access, body.enabled)
        out = TwinChatOut(
            chat=await _one_summary(session, await load_viewer(session, user), chat_uuid),
            message=views.message_out(access.chat, saved[0], "expert") if saved else None,
        )
    await events.safely("chat", events.chats_changed(user.id, [out.chat]))
    await hooks.notify_saved(access.chat, saved)
    return out


@router.post("/{chat_id}/typing", status_code=204, response_class=Response)
async def typing(chat_id: str, body: TypingIn | None = None, user: User = CurrentUser) -> Response:
    """"I am typing" (or I stopped) to the other side of the chat. `on` goes
    out at most once every 3 s per user and chat; the rest is ignored."""
    chat_uuid = parse_chat_id(chat_id)
    on = body.on if body is not None else True
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid)
    await events.safely("typing", events.typing(
        chat_uuid, user.id, access.other_user_id, TypingEvent(chat_id=str(chat_uuid), who=access.role, on=on)))
    return Response(status_code=204)



@router.post("/{chat_id}/arrive", response_model=ArriveOut)
async def arrive(chat_id: str, user: User = CurrentUser) -> ArriveOut:
    """The user landed in the chat. The first time,
    while the twin is effective, it starts the twin's first reply: the
    pending bubble is created before answering (it comes back here and as a
    `message` event) and the model runs in the background. Idempotent: the
    first arrival is claimed with one UPDATE ... WHERE first_reply_at IS NULL,
    so two tabs never start it twice. Only the chat's user (the expert: 403)."""
    chat_uuid = parse_chat_id(chat_id)
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid)
        if access.role != "user":
            fail(403, "not_the_user")
        claimed = await twin.claim_first_reply(session, chat_uuid)
    turn = await twin.begin(chat_uuid) if claimed else None
    if turn is None:
        return ArriveOut(started=False, message=None)
    twin.continue_turn(turn)
    return ArriveOut(started=True, message=views.message_out(turn.chat, turn.message, "user"))


def _only_the_user(access: ChatAccess) -> None:
    if access.role != "user":
        fail(403, "not_the_user")


@router.get("/{chat_id}/expert", response_model=ExpertProfileOut)
async def expert(chat_id: str, user: User = CurrentUser) -> ExpertProfileOut:
    """The expert's public profile with their consultations and prices (only the chat's user)."""
    chat_uuid = parse_chat_id(chat_id)
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid)
        _only_the_user(access)
        return await expert_profile.load_expert_profile(session, access.chat)


@router.get("/{chat_id}/consultations/{consultation_id}/join", response_model=JoinOut)
async def consultation_join(chat_id: str, consultation_id: str, user: User = CurrentUser) -> JoinOut:
    """The Meet room state of one consultation, for either side of the chat.
    The link travels only while the room is open; a consultation without Meet
    has nothing to join (404)."""
    chat_uuid = parse_chat_id(chat_id)
    try:
        consultation_uuid = uuid.UUID(consultation_id)
    except ValueError:
        fail(404, "consultation_not_found")
    async with db_manager.session() as session:
        await load_chat_for(session, user, chat_uuid)
        consultation = await session.get(ExpertConsultation, consultation_uuid)
        if consultation is None or consultation.chat_id != chat_uuid:
            fail(404, "consultation_not_found")
        out = join_state(consultation, datetime.now(UTC))
    if out is None:
        fail(404, "join_unavailable")
    return out


@router.post("/{chat_id}/consultation", response_model=ConsultationOut)
async def start_consultation(chat_id: str, body: ConsultationIn, user: User = CurrentUser) -> ConsultationOut:
    """Simulated: the twin's pending bubble now; about a second later its fixed text and
    a `slots` message with three times, as events. Not a twin turn: it works with the twin
    paused or finished. Only the chat's user."""
    chat_uuid = parse_chat_id(chat_id)
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid, lock=True)
        _only_the_user(access)
        pending = await consultation.start(session, access, body.duration_minutes)
        out = ConsultationOut(message=views.message_out(access.chat, pending, "user"))
    await hooks.notify_saved(access.chat, [pending])
    consultation.schedule_finish(chat_uuid, pending.id, body.duration_minutes)
    return out


async def _calendar_before_lock(chat_id: uuid.UUID) -> list[Interval]:
    """The expert's Google busy times, read before the chat's lock is taken (a slow
    Google never holds it). 503 `calendar_unavailable` when it can't be read."""
    if not get_settings().app.expert_calendar_enabled:
        return []
    async with db_manager.session() as session:
        expert_id = (await session.execute(
            select(ExpertChat.expert_id).where(ExpertChat.id == chat_id))).scalar_one_or_none()
        if expert_id is None:
            return []
        try:
            return await google_calendar.busy_for_booking(session, expert_id, datetime.now(UTC))
        except google_calendar.CalendarUnreadable:
            fail(503, "calendar_unavailable")


@router.post("/{chat_id}/slots/{message_id}", response_model=PickOut)
async def pick_slot(chat_id: str, message_id: str, body: PickIn, user: User = CurrentUser) -> PickOut:
    """Pick one of the times of a `slots` message: books the simulated consultation. Once picked,
    the message takes no other pick (409 `already_picked`). Only the chat's user."""
    chat_uuid = parse_chat_id(chat_id)
    try:
        message_uuid = uuid.UUID(message_id)
    except ValueError:
        fail(404, "message_not_found")
    async with db_manager.session() as session:
        # Only the chat's user, checked before any Google call (no lock yet).
        _only_the_user(await load_chat_for(session, user, chat_uuid))
    google_busy = await _calendar_before_lock(chat_uuid)
    async with db_manager.session() as session:
        access = await load_chat_for(session, user, chat_uuid, lock=True)
        _only_the_user(access)
        outcome = await consultation.pick(session, access, message_uuid, body.option_id, google_busy=google_busy)
    if isinstance(outcome, consultation.PickConflict):
        # The fresh proposal was committed with the expired one: publish it before the 409.
        await hooks.notify_saved(access.chat, outcome.saved)
        fail(409, "slot_taken")
    out = PickOut(slots=views.message_out(access.chat, outcome.slots, "user"),
                  booked=views.message_out(access.chat, outcome.booked, "user"))
    await hooks.notify_saved(access.chat, outcome.saved)
    if outcome.consultation is not None:
        # No cache drop: Wi's own bookings are checked in the database, not in Google.
        # Both calendars, the Meet link, then a WhatsApp message to each (saved with the booking).
        booking_jobs.kick()
        await events.safely("consultation_changed", events.consultation_changed(
            access.expert_user_id, str(outcome.consultation.id),
            str(outcome.consultation.chat_id) if outcome.consultation.chat_id else None, "booked",
            also_user_id=outcome.consultation.user_id,
        ))
    return out
