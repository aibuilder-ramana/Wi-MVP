"""/api/me: the expert's Calendar (N05), behind EXPERT_CALENDAR_ENABLED.

    GET    /availability                      the weekly range and future days off
    PUT    /availability                      save it (time zone: the expert's user's)
    POST   /time-off                          add a date range
    DELETE /time-off/{id}                     remove it
    GET    /calendar?from=YYYY-MM-DD&days=14  next, the range's days, availability, Google stub
    GET    /consultations?when=past&cursor=   past and canceled, newest first, 20 per page
    GET    /consultations/{id}                the consultation page
    POST   /consultations/{id}/seen           mark it seen (idempotent)
    POST   /consultations/{id}/cancel         cancel a future booked one
    GET    /expert/twin/to-teach              the Twin badge's list (needs training on too)
    POST   /expert/twin/to-teach/{message_id}/dismiss

The expert is always the signed-in user's own expert row; no expert_id comes
from the body. Every query filters by it. Never log client names or messages.
"""
import logging
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    Expert,
    ExpertAvailability,
    ExpertChat,
    ExpertChatMessage,
    ExpertConsultation,
    ExpertTimeOff,
    User,
)
from wi_common.db.session import db_manager
from wi_common.utils.timezones import valid_timezone
from wi_expert.auth import CurrentUser
from wi_expert.config import get_settings
from wi_expert.expert_chats import actions, events, hooks, views
from wi_expert.expert_chats.consultation import MARKET_ZONES
from wi_expert.expert_chats.expert_profile import format_price
from wi_expert.expert_onboarding.router import fail

from . import google, jobs, to_teach
from .join import JOIN_OPENS_BEFORE, join_state
from .schemas import (
    AvailabilityIn,
    AvailabilityOut,
    AvailabilityResponse,
    CalendarDayOut,
    CalendarOut,
    ClientAvatar,
    ConsultationOut,
    ConsultationsPageOut,
    TimeOffIn,
    TimeOffOut,
    ToTeachItemOut,
    ToTeachOut,
)

logger = logging.getLogger("wi_expert.expert_calendar")
MIN_NOTICE_CHOICES = (120, 720, 1_440, 2_880)
PAGE_SIZE = 20
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def require_calendar_enabled() -> None:
    if not get_settings().app.expert_calendar_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/api/me", tags=["expert-calendar"], dependencies=[Depends(require_calendar_enabled)])


async def _expert(session: AsyncSession, user: User) -> Expert:
    expert = (await session.execute(select(Expert).where(Expert.user_id == user.id))).scalar_one_or_none()
    if expert is None:
        fail(404, "no_expert")
    return expert


async def _zone(session: AsyncSession, expert: Expert) -> str:
    """The saved availability's zone; otherwise the expert's own (see _expert_zone)."""
    availability = await session.get(ExpertAvailability, expert.id)
    if availability is not None and valid_timezone(availability.timezone):
        return availability.timezone
    return await _expert_zone(session, expert)


async def _expert_zone(session: AsyncSession, expert: Expert, device_zone: str | None = None) -> str:
    """The expert's zone: their device's (sent with the availability), else their
    user's, else their market's (D40), else UTC. Never UTC by default for a real
    expert: their 9:00 in UTC is 4:00 AM in New York."""
    timezone = (await session.execute(select(User.timezone).where(User.id == expert.user_id))).scalar_one_or_none()
    for candidate in (device_zone, timezone, MARKET_ZONES.get(expert.market or "")):
        if candidate and valid_timezone(candidate):
            return candidate
    return "UTC"


def _availability_out(row: ExpertAvailability) -> AvailabilityOut:
    return AvailabilityOut(
        weekdays=row.weekdays, start_minute=row.start_minute, end_minute=row.end_minute,
        max_per_day=row.max_per_day, min_notice_minutes=row.min_notice_minutes, timezone=row.timezone,
    )


def _time_off_out(row: ExpertTimeOff) -> TimeOffOut:
    return TimeOffOut(id=str(row.id), starts_on=row.starts_on, ends_on=row.ends_on)


def _stage(consultation: ExpertConsultation, now: datetime) -> Literal["before", "now", "after"]:
    if now < consultation.starts_at - JOIN_OPENS_BEFORE:
        return "before"
    if now < consultation.ends_at:
        return "now"
    return "after"


def _when_label(starts_at: datetime, zone_name: str) -> str:
    local = starts_at.astimezone(ZoneInfo(zone_name))
    hour = local.hour % 12 or 12
    return (f"{_WEEKDAYS[local.weekday()]}, {_MONTHS[local.month - 1]} {local.day} "
            f"at {hour}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}")


def _rows_query(expert_id: uuid.UUID) -> Any:
    return (
        select(ExpertConsultation, User.name, User.avatar_url, ExpertChat.topic)
        .join(User, User.id == ExpertConsultation.user_id)
        .outerjoin(ExpertChat, ExpertChat.id == ExpertConsultation.chat_id)
        .where(ExpertConsultation.expert_id == expert_id)
    )


def _out(row: Any, zone: str, now: datetime) -> ConsultationOut:
    consultation, user_name, avatar_url, topic = row
    name = user_name or views.NO_NAME_USER
    return ConsultationOut(
        id=str(consultation.id), chat_id=str(consultation.chat_id) if consultation.chat_id else None,
        client_name=name, client_avatar=ClientAvatar(url=avatar_url, initials=views.initials(name)),
        topic=topic, starts_at=consultation.starts_at, ends_at=consultation.ends_at,
        duration_minutes=consultation.duration_minutes,
        price=format_price(consultation.price_minor, consultation.currency),
        price_minor=consultation.price_minor, currency=consultation.currency,
        simulated=consultation.simulated, join=join_state(consultation, now), status=consultation.status,
        stage=_stage(consultation, now),
        seen_by_expert_at=consultation.seen_by_expert_at, canceled_at=consultation.canceled_at,
        canceled_by=consultation.canceled_by, timezone=zone,
    )


async def _one_row(session: AsyncSession, expert_id: uuid.UUID, consultation_id: uuid.UUID) -> Any:
    return (await session.execute(_rows_query(expert_id).where(ExpertConsultation.id == consultation_id))).first()


@router.get("/availability", response_model=AvailabilityResponse)
async def get_availability(user: User = CurrentUser) -> AvailabilityResponse:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        availability = await session.get(ExpertAvailability, expert.id)
        zone = await _zone(session, expert)
        today = datetime.now(ZoneInfo(zone)).date()
        time_off = list((await session.execute(
            select(ExpertTimeOff).where(ExpertTimeOff.expert_id == expert.id, ExpertTimeOff.ends_on >= today)
            .order_by(ExpertTimeOff.starts_on)
        )).scalars())
        return AvailabilityResponse(
            availability=_availability_out(availability) if availability else None,
            time_off=[_time_off_out(row) for row in time_off],
            timezone=availability.timezone if availability else zone,
        )


@router.put("/availability", response_model=AvailabilityOut)
async def put_availability(body: AvailabilityIn, user: User = CurrentUser) -> AvailabilityOut:
    if body.start_minute % 30 or body.end_minute % 30:
        fail(422, "validation", field="start_minute")
    if body.start_minute >= body.end_minute:
        fail(422, "validation", field="end_minute")
    if body.min_notice_minutes not in MIN_NOTICE_CHOICES:
        fail(422, "validation", field="min_notice_minutes")
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        zone = await _expert_zone(session, expert, body.timezone)
        availability = await session.get(ExpertAvailability, expert.id)
        if availability is None:
            availability = ExpertAvailability(expert_id=expert.id)
            session.add(availability)
        availability.windows = None
        availability.weekdays = body.weekdays
        availability.start_minute = body.start_minute
        availability.end_minute = body.end_minute
        availability.max_per_day = body.max_per_day
        availability.min_notice_minutes = body.min_notice_minutes
        availability.timezone = zone
        await session.flush()
        return _availability_out(availability)


@router.post("/time-off", response_model=TimeOffOut, status_code=201)
async def add_time_off(body: TimeOffIn, user: User = CurrentUser) -> TimeOffOut:
    if body.starts_on > body.ends_on:
        fail(422, "validation", field="ends_on")
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        row = ExpertTimeOff(expert_id=expert.id, starts_on=body.starts_on, ends_on=body.ends_on)
        session.add(row)
        await session.flush()
        return _time_off_out(row)


@router.delete("/time-off/{time_off_id}", status_code=204)
async def delete_time_off(time_off_id: str, user: User = CurrentUser) -> Response:
    try:
        row_id = uuid.UUID(time_off_id)
    except ValueError:
        fail(404, "time_off_not_found")
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        row = await session.get(ExpertTimeOff, row_id)
        if row is None or row.expert_id != expert.id:
            fail(404, "time_off_not_found")
        await session.delete(row)
    return Response(status_code=204)


@router.get("/calendar", response_model=CalendarOut)
async def calendar(
    from_: Annotated[date | None, Query(alias="from")] = None,
    days: Annotated[int, Query(ge=1, le=31)] = 14,
    user: User = CurrentUser,
) -> CalendarOut:
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        zone = await _zone(session, expert)
        now = datetime.now(UTC)
        local_zone = ZoneInfo(zone)
        first = from_ or now.astimezone(local_zone).date()
        start = datetime.combine(first, time.min, tzinfo=local_zone).astimezone(UTC)
        end = datetime.combine(first + timedelta(days=days), time.min, tzinfo=local_zone).astimezone(UTC)
        rows = (await session.execute(
            _rows_query(expert.id).where(
                ExpertConsultation.status == "booked",
                ExpertConsultation.starts_at >= start,
                ExpertConsultation.starts_at < end,
            ).order_by(ExpertConsultation.starts_at)
        )).all()
        by_day: dict[date, list[ConsultationOut]] = {}
        for row in rows:
            local_date = row[0].starts_at.astimezone(local_zone).date()
            by_day.setdefault(local_date, []).append(_out(row, zone, now))
        next_row = (await session.execute(
            _rows_query(expert.id).where(
                ExpertConsultation.status == "booked", ExpertConsultation.ends_at > now,
            ).order_by(ExpertConsultation.starts_at).limit(1)
        )).first()
        availability = await session.get(ExpertAvailability, expert.id)
        return CalendarOut(
            timezone=zone,
            availability=_availability_out(availability) if availability else None,
            google=await google.status(session, expert),
            next=_out(next_row, zone, now) if next_row else None,
            days=[CalendarDayOut(date=day, consultations=by_day[day]) for day in sorted(by_day)],
            month=None,
        )


@router.post("/calendar/google/disconnect", status_code=204)
async def disconnect_google_calendar(user: User = CurrentUser) -> Response:
    """Calendar stops using Google: the connection itself is kept (the Wi
    agent may use it) and events already created stay in the calendar."""
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        expert.calendar_google_connection_id = None
        expert_id = expert.id
        await session.flush()
    await google.invalidate(expert_id)
    await google.forget_error(expert_id)
    return Response(status_code=204)


@router.get("/consultations", response_model=ConsultationsPageOut)
async def past_consultations(
    when: Literal["past"] = "past",
    cursor: str | None = None,
    user: User = CurrentUser,
) -> ConsultationsPageOut:
    del when  # the only list for now; kept in the contract for the future
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        zone = await _zone(session, expert)
        now = datetime.now(UTC)
        query = _rows_query(expert.id).where(or_(
            ExpertConsultation.status == "canceled", ExpertConsultation.ends_at <= now,
        ))
        if cursor:
            try:
                cursor_id = uuid.UUID(cursor)
            except ValueError:
                fail(422, "validation", field="cursor")
            anchor = await _one_row(session, expert.id, cursor_id)
            if anchor is None:
                fail(422, "validation", field="cursor")
            current = anchor[0]
            query = query.where(or_(
                ExpertConsultation.starts_at < current.starts_at,
                and_(ExpertConsultation.starts_at == current.starts_at, ExpertConsultation.id < current.id),
            ))
        rows = (await session.execute(
            query.order_by(ExpertConsultation.starts_at.desc(), ExpertConsultation.id.desc()).limit(PAGE_SIZE + 1)
        )).all()
        page = rows[:PAGE_SIZE]
        return ConsultationsPageOut(
            consultations=[_out(row, zone, now) for row in page],
            next_cursor=str(page[-1][0].id) if len(rows) > PAGE_SIZE else None,
        )


@router.get("/consultations/{consultation_id}", response_model=ConsultationOut)
async def consultation_page(consultation_id: str, user: User = CurrentUser) -> ConsultationOut:
    try:
        row_id = uuid.UUID(consultation_id)
    except ValueError:
        fail(404, "consultation_not_found")
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        zone = await _zone(session, expert)
        row = await _one_row(session, expert.id, row_id)
        if row is None:
            fail(404, "consultation_not_found")
        return _out(row, zone, datetime.now(UTC))


@router.post("/consultations/{consultation_id}/seen", status_code=204)
async def mark_seen(consultation_id: str, user: User = CurrentUser) -> Response:
    try:
        row_id = uuid.UUID(consultation_id)
    except ValueError:
        fail(404, "consultation_not_found")
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        consultation = (await session.execute(
            select(ExpertConsultation).where(
                ExpertConsultation.id == row_id, ExpertConsultation.expert_id == expert.id,
            ).with_for_update()
        )).scalar_one_or_none()
        if consultation is None:
            fail(404, "consultation_not_found")
        if consultation.seen_by_expert_at is None:
            consultation.seen_by_expert_at = datetime.now(UTC)
            await session.flush()
        expert_user_id = expert.user_id
        chat_id = consultation.chat_id
    await events.safely("consultation_changed", events.consultation_changed(
        expert_user_id, str(row_id), str(chat_id) if chat_id else None, "booked",
    ))
    return Response(status_code=204)


@router.post("/consultations/{consultation_id}/cancel", response_model=ConsultationOut)
async def cancel_consultation(consultation_id: str, user: User = CurrentUser) -> ConsultationOut:
    return await cancel_for_expert(consultation_id, user)


async def cancel_for_expert(consultation_id: str, user: User) -> ConsultationOut:
    """Cancel a future booked consultation of this expert: the chat line, the
    Google event and the live update."""
    try:
        row_id = uuid.UUID(consultation_id)
    except ValueError:
        fail(404, "consultation_not_found")
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        zone = await _zone(session, expert)
        now = datetime.now(UTC)
        consultation = (await session.execute(
            select(ExpertConsultation).where(
                ExpertConsultation.id == row_id, ExpertConsultation.expert_id == expert.id,
            ).with_for_update()
        )).scalar_one_or_none()
        if consultation is None:
            fail(404, "consultation_not_found")
        if consultation.status != "booked" or consultation.ends_at <= now:
            fail(409, "not_cancelable")
        consultation.status = "canceled"
        consultation.canceled_at = now
        consultation.canceled_by = "expert"
        await jobs.add(session, consultation.id, jobs.CANCEL)
        chat = await session.get(ExpertChat, consultation.chat_id) if consultation.chat_id else None
        line = None
        if chat is not None:
            line = actions.new_message(
                chat.id, sender="system", kind="system",
                body=f"The consultation on {_when_label(consultation.starts_at, zone)} was canceled.",
                meta={"event": "consultation_canceled", "consultation_id": str(consultation.id)},
            )
            await actions.save_messages(session, [line])
        await session.flush()
        row = await _one_row(session, expert.id, row_id)
        out = _out(row, zone, now)
        expert_user_id = expert.user_id
        expert_id = expert.id
        chat_id = consultation.chat_id
        client_user_id = consultation.user_id
    await google.invalidate(expert_id)
    jobs.kick()
    if line is not None and chat is not None:
        await hooks.notify_saved(chat, [line])
    await events.safely("consultation_changed", events.consultation_changed(
        expert_user_id, str(row_id), str(chat_id) if chat_id else None, "canceled",
        also_user_id=client_user_id,
    ))
    return out


@router.get("/expert/twin/to-teach", response_model=ToTeachOut)
async def to_teach_list(user: User = CurrentUser) -> ToTeachOut:
    if not get_settings().app.expert_twin_training_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        total, found = await to_teach.items(session, expert.id, limit=3)
        return ToTeachOut(count=total, items=[
            ToTeachItemOut(
                id=item.id, kind=item.kind, question=item.question, wrong_answer=item.wrong_answer,
                first_name=item.first_name, chat_id=item.chat_id, source_id=item.source_id,
                source_title=item.source_title, pending_points=item.pending_points, test_run_id=item.test_run_id,
                example_id=item.example_id, approved_answer=item.approved_answer, answer=item.answer,
                ran_at=item.ran_at,
            )
            for item in found
        ])


@router.post("/expert/twin/to-teach/{message_id}/dismiss", status_code=204)
async def dismiss_to_teach(message_id: str, user: User = CurrentUser) -> Response:
    if not get_settings().app.expert_twin_training_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        message_uuid = uuid.UUID(message_id)
    except ValueError:
        fail(404, "message_not_found")
    async with db_manager.session() as session:
        expert = await _expert(session, user)
        message = (await session.execute(
            select(ExpertChatMessage).join(ExpertChat, ExpertChat.id == ExpertChatMessage.chat_id).where(
                ExpertChatMessage.id == message_uuid,
                ExpertChat.expert_id == expert.id,
                ExpertChatMessage.sender == "twin",
                ExpertChatMessage.meta["cannot_answer"].astext == "true",
            ).with_for_update()
        )).scalar_one_or_none()
        if message is None:
            fail(404, "message_not_found")
        message.meta = {**(message.meta or {}), "teach_dismissed_at": datetime.now(UTC).isoformat()}
        await session.flush()
    return Response(status_code=204)
