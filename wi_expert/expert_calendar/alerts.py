"""When the expert changes Google Calendar directly and it touches a booked call.

    GET    /api/me/calendar-alerts                 open alerts (checks Google first)
    POST   /api/me/calendar-alerts/{id}/resolve    keep | cancel | restore
    POST   /webhooks/expert-calendar               Google's push for a watched calendar

Two ways in, one check (`reconcile`): the push, when EXPERT_CALENDAR_WEBHOOK_URL
is set, and a loop every EXPERT_CALENDAR_CHECK_SECONDS as the backup (Google
does not promise delivery). Wi never moves or cancels a booking by itself. Never
log event titles, guests or client names."""
import asyncio
import hmac
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from wi_common.db.models import (
    Expert,
    ExpertCalendarAlert,
    ExpertCalendarWatch,
    ExpertConsultation,
    GoogleConnection,
    User,
)
from wi_common.db.session import db_manager
from wi_expert.auth import CurrentUser
from wi_expert.config import get_settings
from wi_expert.expert_chats import events, views
from wi_expert.expert_onboarding.router import fail

from . import google, loader
from .router import _zone, cancel_for_expert, require_calendar_enabled
from .schemas import AlertOut, AlertsOut, ResolveIn
from .setup import v2_expert

logger = logging.getLogger("wi_expert.expert_calendar.alerts")

AlertKind = Literal["conflict", "event_moved", "event_deleted"]
WATCH_TTL = timedelta(days=7)
RENEW_WITHIN = timedelta(days=1)
# Wi's own events carry this in their description (google._event_body).
OWN_EVENT_MARK = "/experts/consultation?id="

router = APIRouter(tags=["expert-calendar-alerts"], dependencies=[Depends(require_calendar_enabled)])
_TASKS: set[asyncio.Task[Any]] = set()


Event = dict[str, Any]
Block = tuple[str, datetime, datetime]     # (event id, start, end)


def _changes(consultation: ExpertConsultation, by_id: dict[str, Event], others: list[Block], missing: Event | None,
             ) -> list[tuple[str, str]]:
    """[(kind, fingerprint)] for one booked consultation."""
    found: list[tuple[str, str]] = []
    event_id = consultation.google_event_id
    if event_id:
        event = by_id.get(event_id) or missing
        if event is None or event.get("status") == "cancelled":
            found.append(("event_deleted", event_id[:120]))
        else:
            start = google._parse_dt((event.get("start") or {}).get("dateTime"))
            end = google._parse_dt((event.get("end") or {}).get("dateTime"))
            if start and end and (start != consultation.starts_at or end != consultation.ends_at):
                found.append(("event_moved", f"{int(start.timestamp())}-{int(end.timestamp())}"))
    for other_id, start, end in others:
        if start < consultation.ends_at and consultation.starts_at < end:
            key = f"{int(start.timestamp())}-{int(end.timestamp())}-{other_id}"
            found.append(("conflict", key[:120]))
    return found


async def _read_calendar(
    connection: GoogleConnection, booked: list[ExpertConsultation], now: datetime,
) -> tuple[list[Event], dict[str, Event]]:
    """The upcoming events, and each booking's event that wasn't among them
    (moved far away, or deleted)."""
    listed = await google.list_events(connection, now) if booked else []
    seen = {e.get("id") for e in listed}
    missing: dict[str, Event] = {}
    for consultation in booked:
        event_id = consultation.google_event_id
        if event_id and event_id not in seen:
            event = await google.get_event(connection, event_id)
            if event is not None:
                missing[event_id] = event
    return listed, missing


def _wanted(booked: list[ExpertConsultation], listed: list[Event], missing: dict[str, Event],
            zone: ZoneInfo) -> set[tuple[uuid.UUID, str, str]]:
    """The alerts the calendar as it is now calls for."""
    by_id = {e["id"]: e for e in listed if e.get("id")}
    own = {c.google_event_id for c in booked if c.google_event_id}
    others: list[Block] = []
    for event in listed:
        if event.get("id") in own or OWN_EVENT_MARK in (event.get("description") or ""):
            continue
        others += [(event.get("id") or "", i.starts_at, i.ends_at) for i in google.busy_from_events([event], zone)]
    return {
        (c.id, kind, fingerprint)
        for c in booked
        for kind, fingerprint in _changes(c, by_id, others, missing.get(c.google_event_id or ""))
    }


async def _save(expert_id: uuid.UUID, user_id: uuid.UUID, wanted: set[tuple[uuid.UUID, str, str]]) -> int:
    new = 0
    async with db_manager.session() as session:
        rows = list((await session.execute(
            select(ExpertCalendarAlert).where(ExpertCalendarAlert.expert_id == expert_id))).scalars())
        for row in rows:
            # A change that was undone in Google leaves no trace, so it can be raised again later.
            if (row.consultation_id, row.kind, row.fingerprint) not in wanted and row.resolved_at is None:
                await session.delete(row)
        for consultation_id, kind, fingerprint in wanted:
            added = await session.execute(insert(ExpertCalendarAlert).values(
                id=uuid.uuid4(), expert_id=expert_id, consultation_id=consultation_id, kind=kind,
                fingerprint=fingerprint,
            ).on_conflict_do_nothing(index_elements=["consultation_id", "kind", "fingerprint"])
                .returning(ExpertCalendarAlert.id))
            if added.first() is not None:
                new += 1
                await events.safely("consultation_changed", events.consultation_changed(
                    user_id, str(consultation_id), None, "booked"))
    return new


async def reconcile(expert_id: uuid.UUID) -> int:
    """Compare the calendar with the upcoming bookings; returns how many alerts
    are new. A failed read changes nothing."""
    now = datetime.now(UTC)
    async with db_manager.session() as session:
        expert = await session.get(Expert, expert_id)
        if expert is None:
            return 0
        connection = await google.connection_for(session, expert)
        if connection is None or not google.usable(connection, expert):
            return 0
        booked = list((await session.execute(
            select(ExpertConsultation).where(
                ExpertConsultation.expert_id == expert_id, ExpertConsultation.status == "booked",
                ExpertConsultation.ends_at > now,
                ExpertConsultation.starts_at < now + timedelta(days=google.HORIZON_DAYS),
            ))).scalars())
        zone = await _zone(session, expert)
        user_id = expert.user_id
    try:
        listed, missing = await _read_calendar(connection, booked, now)
    except Exception as error:  # noqa: BLE001 - never raise an alert from a failed read
        logger.warning("calendar check failed", extra={"expert_id": str(expert_id), "error": type(error).__name__})
        return 0
    new = await _save(expert_id, user_id, _wanted(booked, listed, missing, ZoneInfo(zone)))
    if new:
        logger.info("calendar alerts raised", extra={"expert_id": str(expert_id), "count": new})
    return new


# ---------------------------------------------------------------- Google push

def _watch_sync(connection: GoogleConnection, body: dict[str, Any]) -> dict[str, Any]:
    answer: dict[str, Any] = google.calendar_service(connection).events().watch(
        calendarId="primary", body=body).execute()
    return answer


def _stop_sync(connection: GoogleConnection, channel_id: str, resource_id: str) -> None:
    google.calendar_service(connection).channels().stop(body={"id": channel_id, "resourceId": resource_id}).execute()


async def _stop_old(expert_id: uuid.UUID, connection: GoogleConnection | None,
                    watch: ExpertCalendarWatch | None) -> None:
    if watch is None or connection is None or not watch.resource_id:
        return
    try:
        await asyncio.wait_for(asyncio.to_thread(_stop_sync, connection, watch.channel_id, watch.resource_id),
                               timeout=google.GOOGLE_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - an unknown channel is ignored by the webhook and expires by itself
        logger.info("could not stop calendar channel", extra={"expert_id": str(expert_id)})


async def _open_channel(expert_id: uuid.UUID, connection: GoogleConnection, address: str) -> bool:
    channel_id, token = str(uuid.uuid4()), secrets.token_urlsafe(32)
    try:
        response = await asyncio.wait_for(asyncio.to_thread(_watch_sync, connection, {
            "id": channel_id, "type": "web_hook", "address": address, "token": token,
            "params": {"ttl": str(int(WATCH_TTL.total_seconds()))},
        }), timeout=google.GOOGLE_TIMEOUT_SECONDS)
    except Exception as error:  # noqa: BLE001 - the loop still checks; try again next round
        logger.warning("calendar watch failed", extra={"expert_id": str(expert_id), "error": type(error).__name__})
        return False
    async with db_manager.session() as session:
        row = await session.get(ExpertCalendarWatch, expert_id)
        if row is None:
            row = ExpertCalendarWatch(expert_id=expert_id)
            session.add(row)
        row.connection_id, row.channel_id, row.token = connection.id, channel_id, token
        row.resource_id = response.get("resourceId")
        row.expires_at = datetime.fromtimestamp(int(response["expiration"]) / 1000, tz=UTC)
    return True


async def ensure_watch(expert_id: uuid.UUID) -> bool:
    """One live channel on the expert's current calendar; the old one is stopped
    when it is about to expire or the expert changed account."""
    address = get_settings().app.expert_calendar_webhook_url
    if not address:
        return False
    async with db_manager.session() as session:
        expert = await session.get(Expert, expert_id)
        if expert is None:
            return False
        connection = await google.connection_for(session, expert)
        old = await session.get(ExpertCalendarWatch, expert_id)
        old_connection = await session.get(GoogleConnection, old.connection_id) if old else None
    usable = connection is not None and google.usable(connection, expert)
    if usable and old and connection and old.connection_id == connection.id \
            and old.expires_at - datetime.now(UTC) > RENEW_WITHIN:
        return True
    await _stop_old(expert_id, old_connection, old)
    if usable and connection is not None:
        return await _open_channel(expert_id, connection, address)
    async with db_manager.session() as session:
        row = await session.get(ExpertCalendarWatch, expert_id)
        if row is not None:
            await session.delete(row)
    return False


def _spawn(job: Any) -> None:  # noqa: ANN401 - a coroutine created next to its scheduler
    task = asyncio.create_task(job)
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


async def _on_push(expert_id: uuid.UUID) -> None:
    await google.invalidate(expert_id)
    await reconcile(expert_id)


@router.post("/webhooks/expert-calendar")
async def calendar_push(request: Request) -> dict[str, str]:
    """No body: the headers name the channel. Unknown channels are acked and
    ignored; a known one with the wrong token is refused."""
    channel_id = request.headers.get("x-goog-channel-id", "")
    async with db_manager.session() as session:
        watch = (await session.execute(
            select(ExpertCalendarWatch).where(ExpertCalendarWatch.channel_id == channel_id))).scalar_one_or_none()
        if watch is None:
            return {"status": "ignored"}
        presented = request.headers.get("x-goog-channel-token", "")
        if not hmac.compare_digest(presented.encode(), watch.token.encode()):
            raise HTTPException(status_code=401, detail="unauthorized")
        expert_id = watch.expert_id
    if request.headers.get("x-goog-resource-state") != "sync":
        _spawn(_on_push(expert_id))
    return {"status": "accepted"}


async def check_all() -> None:
    """One round of the backup loop: watches for connected experts, a check for
    those with a call coming."""
    now = datetime.now(UTC)
    async with db_manager.session() as session:
        connected = list((await session.execute(
            select(Expert.id).where(Expert.calendar_google_connection_id.is_not(None)))).scalars())
        with_calls = set((await session.execute(
            select(ExpertConsultation.expert_id).where(
                ExpertConsultation.status == "booked", ExpertConsultation.ends_at > now))).scalars())
    for expert_id in connected:
        try:
            await ensure_watch(expert_id)
            if expert_id in with_calls:
                await reconcile(expert_id)
        except Exception:  # noqa: BLE001 - one expert's failure must not stop the others
            logger.error("calendar check crashed", exc_info=True, extra={"expert_id": str(expert_id)})


MISSING_AFTER = timedelta(minutes=2)


async def create_missing_events(now: datetime) -> None:
    """A booked, future call whose Google event was never made (the service
    restarted, or Google failed three times): make it now. Idempotent: the
    event step re-checks the row and the Meet request id is the call's id."""
    async with db_manager.session() as session:
        missing = list((await session.execute(
            select(ExpertConsultation.id)
            .join(Expert, Expert.id == ExpertConsultation.expert_id)
            .where(ExpertConsultation.status == "booked", ExpertConsultation.google_event_id.is_(None),
                   ExpertConsultation.starts_at > now, ExpertConsultation.created_at < now - MISSING_AFTER,
                   Expert.calendar_google_connection_id.is_not(None)))).scalars())
    for consultation_id in missing:
        try:
            await google.create_event_for_consultation(consultation_id)
        except Exception:  # noqa: BLE001 - next round tries again
            logger.warning("missing calendar event not created", extra={"consultation_id": str(consultation_id)})


MISSING_EVERY_SECONDS = 60


async def run_missing_events_loop() -> None:
    while True:
        await asyncio.sleep(MISSING_EVERY_SECONDS)
        try:
            await create_missing_events(datetime.now(UTC))
        except Exception:  # noqa: BLE001 - the loop outlives a bad round
            logger.error("missing calendar events round failed", exc_info=True)


async def run_loop() -> None:
    seconds = max(10, get_settings().app.expert_calendar_check_seconds)
    while True:
        await asyncio.sleep(seconds)
        try:
            await check_all()
        except Exception:  # noqa: BLE001 - the loop outlives a bad round
            logger.error("calendar check round failed", exc_info=True)


# ---------------------------------------------------------------- the expert's side

@router.get("/api/me/calendar-alerts", response_model=AlertsOut)
async def list_alerts(user: User = CurrentUser) -> AlertsOut:
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        expert_id = expert.id
    await reconcile(expert_id)
    now = datetime.now(UTC)
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        zone = await _zone(session, expert)
        rows = (await session.execute(
            select(ExpertCalendarAlert, ExpertConsultation.starts_at, User.name)
            .join(ExpertConsultation, ExpertConsultation.id == ExpertCalendarAlert.consultation_id)
            .join(User, User.id == ExpertConsultation.user_id)
            .where(ExpertCalendarAlert.expert_id == expert_id, ExpertCalendarAlert.resolved_at.is_(None),
                   ExpertConsultation.status == "booked", ExpertConsultation.ends_at > now)
            .order_by(ExpertConsultation.starts_at, ExpertCalendarAlert.created_at))).all()
    return AlertsOut(alerts=[
        AlertOut(id=str(alert.id), kind=cast(AlertKind, alert.kind), consultation_id=str(alert.consultation_id),
                 client_name=name or views.NO_NAME_USER, starts_at=starts_at, timezone=zone)
        for alert, starts_at, name in rows
    ])


@router.post("/api/me/calendar-alerts/{alert_id}/resolve", status_code=204)
async def resolve(alert_id: str, body: ResolveIn, user: User = CurrentUser) -> None:
    try:
        row_id = uuid.UUID(alert_id)
    except ValueError:
        fail(404, "alert_not_found")
    async with db_manager.session() as session:
        expert = await v2_expert(session, user)
        alert = await session.get(ExpertCalendarAlert, row_id)
        if alert is None or alert.expert_id != expert.id or alert.resolved_at is not None:
            fail(404, "alert_not_found")
        kind, consultation_id, expert_id = alert.kind, alert.consultation_id, expert.id
    if body.action == "cancel":
        await cancel_for_expert(str(consultation_id), user)
    elif body.action == "restore":
        if kind == "conflict":
            fail(422, "validation", field="action")
        if not await google.restore_event(consultation_id):
            fail(502, "google_failed")
    async with db_manager.session() as session:
        alert = await session.get(ExpertCalendarAlert, row_id)
        if alert is not None:
            if body.action == "restore":
                await session.delete(alert)
            else:
                alert.resolved_at, alert.resolution = datetime.now(UTC), body.action
    await google.invalidate(expert_id)
