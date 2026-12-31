"""/api/me: the redesigned availability screen (EXPERT_AVAILABILITY_V2).

    GET    /availability/setup     the settings, saved or suggested, and what the screen shows around them
    PUT    /availability/setup     save them ("Start taking bookings" / "Save changes")
    POST   /availability/preview   two weeks of open, busy and booked times for unsaved settings
    POST   /availability/interpret "Tell Wi": a sentence -> proposed settings or one change (nothing is saved)
    PUT    /availability/paused    pause or resume bookings
    POST   /openings               open one extra window on one date
    DELETE /openings/{id}          remove it

A 404 on GET /availability/setup means this expert still gets the old screen.
"""
import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertAvailability, ExpertExtraOpening, ExpertOffering, ExpertTimeOff, User
from wi_common.db.session import db_manager
from wi_common.expert_handles import public_profile_path
from wi_common.utils.phone import national_number
from wi_common.utils.timezones import valid_timezone
from wi_expert.auth import CurrentUser, TrainingUser
from wi_expert.config import get_settings
from wi_expert.expert_chats.expert_profile import format_price
from wi_expert.expert_onboarding.router import fail

from . import google, interpret, loader
from .router import _expert, _expert_zone, require_calendar_enabled
from .schemas import (
    InterpretIn,
    InterpretOut,
    OfferingBrief,
    OpeningIn,
    OpeningOut,
    PausedIn,
    PreviewDay,
    PreviewIn,
    PreviewOut,
    Settings,
    SetupOut,
    Span,
    TimeOffOut,
)
from .slots import Availability, Interval, plan_days

logger = logging.getLogger("wi_expert.expert_calendar.setup")

NOTICE_CHOICES = (60, 120, 240, 720, 1_440, 2_880)
GAP_CHOICES = (0, 10, 15, 30, 60)
HORIZON_CHOICES = (7, 14, 30)
PREVIEW_DAYS = 14
MAX_RANGES_A_DAY = 4
# What an expert who never saved anything starts from (the design's defaults).
DEFAULT_WINDOWS = [[[17 * 60, 21 * 60]]] * 5 + [[], []]


def is_v2(user: User, expert: Expert) -> bool:
    """EXPERT_AVAILABILITY_V2: "" off, "*" everyone, else phone numbers or emails, comma separated."""
    raw = get_settings().app.expert_availability_v2.strip()
    if not raw:
        return False
    if raw == "*":
        return True
    entries = [item.strip() for item in raw.split(",") if item.strip()]
    emails = {item.lower() for item in entries if "@" in item}
    phones = {national_number(item) for item in entries if "@" not in item}
    if expert.email and expert.email.lower() in emails:
        return True
    return user.phone_number is not None and national_number(user.phone_number) in phones


async def v2_expert(session: AsyncSession, user: User) -> Expert:
    expert = await _expert(session, user)
    if not is_v2(user, expert):
        raise HTTPException(status_code=404, detail="Not Found")
    return expert


router = APIRouter(prefix="/api/me", tags=["expert-availability"], dependencies=[Depends(require_calendar_enabled)])


def check_settings(settings: Settings) -> None:
    """422 unless the settings can be saved (the preview accepts the same ones)."""
    if len(settings.windows) != 7:
        fail(422, "validation", field="windows")
    for ranges in settings.windows:
        if len(ranges) > MAX_RANGES_A_DAY:
            fail(422, "validation", field="windows")
        for pair in ranges:
            if len(pair) != 2 or not 0 <= pair[0] < pair[1] <= 1440 or pair[0] % 15 or pair[1] % 15:
                fail(422, "validation", field="windows")
    if settings.min_notice_minutes not in NOTICE_CHOICES:
        fail(422, "validation", field="min_notice_minutes")
    if settings.gap_minutes not in GAP_CHOICES:
        fail(422, "validation", field="gap_minutes")
    if settings.horizon_days not in HORIZON_CHOICES:
        fail(422, "validation", field="horizon_days")
    if not valid_timezone(settings.timezone):
        fail(422, "validation", field="timezone")


def _envelope(windows: list[list[list[int]]]) -> tuple[int, int, int]:
    """weekdays, start, end for the single-range columns: the widest reading of `windows`, on half hours."""
    mask = sum(1 << day for day, ranges in enumerate(windows) if ranges)
    pairs = [pair for ranges in windows for pair in ranges]
    start = min(pair[0] for pair in pairs) // 30 * 30
    end = -(-max(pair[1] for pair in pairs) // 30) * 30
    return mask, start, end


def _settings_of(row: ExpertAvailability) -> Settings:
    if row.windows is not None:
        windows = [[list(pair) for pair in day] for day in row.windows]
    else:
        windows = [[[row.start_minute, row.end_minute]] if row.weekdays & (1 << d) else [] for d in range(7)]
    return Settings(
        windows=windows, max_per_day=row.max_per_day, min_notice_minutes=row.min_notice_minutes,
        gap_minutes=row.gap_minutes, horizon_days=row.horizon_days, timezone=row.timezone,
    )


async def _offerings(session: AsyncSession, expert_id: uuid.UUID) -> list[OfferingBrief]:
    rows = (await session.execute(
        select(ExpertOffering).where(ExpertOffering.expert_id == expert_id).order_by(ExpertOffering.duration_minutes)
    )).scalars().all()
    return [OfferingBrief(duration_minutes=r.duration_minutes, price=format_price(r.price_minor, r.currency))
            for r in rows]


def _public_url(expert: Expert) -> str | None:
    """None (and an error logged) for a finished expert with no handle, which
    shouldn't happen: handles are assigned when sign-up finishes."""
    if expert.public_slug:
        return get_settings().app.public_page_link(public_profile_path(expert.public_slug))
    if expert.lifecycle != "onboarding":
        logger.error("finished expert has no public handle", extra={"expert_id": str(expert.id)})
    return None


@router.get("/availability/setup", response_model=SetupOut)
async def get_setup(user: User = CurrentUser) -> SetupOut:
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        row = await session.get(ExpertAvailability, expert.id)
        zone = row.timezone if row else await _expert_zone(session, expert)
        today = datetime.now(ZoneInfo(zone)).date()
        time_off = (await session.execute(
            select(ExpertTimeOff).where(ExpertTimeOff.expert_id == expert.id, ExpertTimeOff.ends_on >= today)
            .order_by(ExpertTimeOff.starts_on))).scalars().all()
        openings = (await session.execute(
            select(ExpertExtraOpening).where(ExpertExtraOpening.expert_id == expert.id,
                                             ExpertExtraOpening.on_date >= today)
            .order_by(ExpertExtraOpening.on_date, ExpertExtraOpening.start_minute))).scalars().all()
        settings = _settings_of(row) if row else Settings(
            windows=DEFAULT_WINDOWS, max_per_day=2, min_notice_minutes=240, gap_minutes=10, horizon_days=14,
            timezone=zone)
        return SetupOut(
            saved=row is not None, paused=bool(row and row.paused), settings=settings,
            time_off=[TimeOffOut(id=str(r.id), starts_on=r.starts_on, ends_on=r.ends_on) for r in time_off],
            openings=[_opening_out(r) for r in openings],
            offerings=await _offerings(session, expert.id),
            google=await google.status(session, expert),
            public_url=_public_url(expert),
        )


@router.put("/availability/setup", response_model=Settings)
async def put_setup(body: Settings, user: User = CurrentUser) -> Settings:
    check_settings(body)
    if not any(body.windows):
        fail(422, "validation", field="windows")
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        row = await session.get(ExpertAvailability, expert.id)
        if row is None:
            row = ExpertAvailability(expert_id=expert.id, paused=False)
            session.add(row)
        row.windows = body.windows
        row.weekdays, row.start_minute, row.end_minute = _envelope(body.windows)
        row.max_per_day = body.max_per_day
        row.min_notice_minutes = body.min_notice_minutes
        row.gap_minutes = body.gap_minutes
        row.horizon_days = body.horizon_days
        row.timezone = body.timezone
        await session.flush()
        return _settings_of(row)


@router.post("/availability/preview", response_model=PreviewOut)
async def preview(body: PreviewIn, user: User = CurrentUser) -> PreviewOut:
    """The same engine the booking uses, run on the unsaved settings. Google's
    events come back as bare times: no titles, guests or places."""
    settings = body.settings
    check_settings(settings)
    now = datetime.now(UTC)
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        row = await session.get(ExpertAvailability, expert.id)
        offerings = await _offerings(session, expert.id)
        lengths = [o.duration_minutes for o in offerings]
        duration = body.duration_minutes if body.duration_minutes in lengths else (lengths[0] if lengths else 30)
        found = await google.prefetch_busy(session, expert.id, now)
        booked = await loader.booked_intervals(session, expert.id, now)
        availability = Availability(
            weekdays=0, start_minute=0, end_minute=0, max_per_day=settings.max_per_day,
            min_notice_minutes=settings.min_notice_minutes, timezone=settings.timezone,
            windows=tuple(tuple((a, b) for a, b in day) for day in settings.windows),
            gap_minutes=settings.gap_minutes, horizon_days=settings.horizon_days,
            paused=bool(row and row.paused),
        )
        plans = plan_days(
            availability=availability, days=PREVIEW_DAYS, now=now, duration_minutes=duration,
            busy=[*booked, *found.intervals], booked=booked,
            time_off=await loader.time_off(session, expert.id, settings.timezone, now),
            openings=await loader.openings(session, expert.id, settings.timezone, now),
        )
        status = await google.status(session, expert)
    zone = ZoneInfo(settings.timezone)

    def on(day: date, intervals: list[Interval]) -> list[Span]:
        start = datetime.combine(day, datetime.min.time(), tzinfo=zone)
        end = start + timedelta(days=1)
        return [Span(starts_at=max(i.starts_at, start), ends_at=min(i.ends_at, end))
                for i in intervals if i.starts_at < end and i.ends_at > start]

    # A booked call also sits on Google: show it once, as booked.
    taken = {(i.starts_at, i.ends_at) for i in booked}
    other = [i for i in found.intervals if (i.starts_at, i.ends_at) not in taken]
    days = []
    for index, plan in enumerate(plans):
        shut = index >= settings.horizon_days
        days.append(PreviewDay(
            date=plan.day, slots=[] if shut else plan.starts, reason="closed" if shut else plan.reason,
            busy=on(plan.day, other), booked=on(plan.day, booked),
        ))
    return PreviewOut(duration_minutes=duration, days=days, google=status)


@router.post("/availability/interpret", response_model=InterpretOut)
async def tell_wi(body: InterpretIn, user: User = TrainingUser) -> InterpretOut:
    check_settings(body.settings)
    async with db_manager.session() as session:
        await v2_expert(session, user)
    try:
        proposal = await interpret.interpret(user.id, body.text, body.settings, datetime.now(UTC))
    except interpret.Unavailable:
        fail(503, "ai_unavailable")
    if proposal.settings is not None:
        check_settings(proposal.settings)
    return proposal


@router.put("/availability/paused", status_code=204)
async def set_paused(body: PausedIn, user: User = CurrentUser) -> Response:
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        row = await session.get(ExpertAvailability, expert.id)
        if row is None:
            fail(409, "no_availability")
        row.paused = body.paused
        await session.flush()
    return Response(status_code=204)


def _opening_out(row: ExpertExtraOpening) -> OpeningOut:
    return OpeningOut(id=str(row.id), on_date=row.on_date, start_minute=row.start_minute, end_minute=row.end_minute)


@router.post("/openings", response_model=OpeningOut, status_code=201)
async def add_opening(body: OpeningIn, user: User = CurrentUser) -> OpeningOut:
    if body.start_minute >= body.end_minute or body.start_minute % 15 or body.end_minute % 15:
        fail(422, "validation", field="start_minute")
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        row = ExpertExtraOpening(expert_id=expert.id, on_date=body.on_date,
                                 start_minute=body.start_minute, end_minute=body.end_minute)
        session.add(row)
        await session.flush()
        return _opening_out(row)


@router.delete("/openings/{opening_id}", status_code=204)
async def delete_opening(opening_id: str, user: User = CurrentUser) -> Response:
    try:
        row_id = uuid.UUID(opening_id)
    except ValueError:
        fail(404, "opening_not_found")
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        row = await session.get(ExpertExtraOpening, row_id)
        if row is None or row.expert_id != expert.id:
            fail(404, "opening_not_found")
        await session.delete(row)
    return Response(status_code=204)
