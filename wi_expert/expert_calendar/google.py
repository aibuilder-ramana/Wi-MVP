"""Google Calendar for the expert's Calendar (block C, G01).

One account only: the GoogleConnection the expert picked in Wi Experts
(`experts.calendar_google_connection_id`). It is used two ways:

- read: the busy intervals of its primary calendar, so `free_slots` never
  offers a time the last read saw busy (cached in Redis for 5 minutes);
- write: one event per consultation, created after the booking commits and
  deleted when the consultation is canceled. The event carries a Google Meet
  link (D37): it is saved on the consultation and sent in the chat, in the
  expert's voice, so the user (who is not invited to the event) can join.

Every Google call is synchronous (google-api-python-client), so it always
runs through `asyncio.to_thread` with a 5 second `wait_for`, never with the
expert's lock taken. A failed read is not fatal: it returns no busy times,
keeps offering from the availability (D30) and leaves an error for Calendar
to show. Never log event titles, guests or client names: expert and
consultation ids only.
"""
import asyncio
import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, TypeVar
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from googleapiclient.errors import HttpError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    Expert,
    ExpertAvailability,
    ExpertChat,
    ExpertChatMessage,
    ExpertConsultation,
    GoogleConnection,
    GoogleConnectionStatus,
    User,
)
from wi_common.db.session import db_manager
from wi_common.google import GoogleOAuthManager
from wi_common.google.grants import mark_invalid_grant
from wi_common.google.oauth import InvalidGoogleGrant
from wi_common.utils.timezones import valid_timezone

from ..config import get_settings
from ..expert_chats import actions, events, hooks
from . import details
from .schemas import GoogleCalendarOut
from .slots import Interval

logger = logging.getLogger("wi_expert.expert_calendar.google")

GOOGLE_TIMEOUT_SECONDS = 5.0
BUSY_TTL_SECONDS = 5 * 60
HORIZON_DAYS = 31  # the furthest an expert can open bookings
MAX_RESULTS = 250
MEET_PREFIX = "https://meet.google.com/"
MEET_URL_MAX = 300
CALENDAR_SCOPES = frozenset({
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/calendar.events",
})
# Not busy: Google's working-location markers and the contacts' birthdays.
_NON_BLOCKING_TYPES = frozenset({"workingLocation", "birthday"})
# A 404/410 on delete means the event is already gone.
_GONE_STATUSES = frozenset({404, 410})

oauth_manager = GoogleOAuthManager()



@dataclass(frozen=True)
class Busy:
    """What the prefetch found: whether the expert has a usable Google
    connection, and the busy intervals (empty when there is none or it failed)."""
    connected: bool
    intervals: list[Interval]
    # False when Google was asked and the read failed (never inferred from Redis).
    read_ok: bool = True


FRESH_FOR_BOOKING_SECONDS = 60


def _read_at_key(expert_id: uuid.UUID) -> str:
    return f"expert-gcal:read-at:{expert_id}"


def _busy_key(expert_id: uuid.UUID) -> str:
    return f"expert-gcal:busy:{expert_id}"


def _error_key(expert_id: uuid.UUID) -> str:
    return f"expert-gcal:error:{expert_id}"


async def _cache_get(expert_id: uuid.UUID) -> list[Interval] | None:
    try:
        raw = await events._redis().get(_busy_key(expert_id))
    except Exception:  # noqa: BLE001 - Redis is a cache; without it we read Google
        logger.warning("google calendar cache read failed", extra={"expert_id": str(expert_id)})
        return None
    if not raw:
        return None
    try:
        pairs = json.loads(raw)
        return [Interval(datetime.fromisoformat(start), datetime.fromisoformat(end)) for start, end in pairs]
    except (TypeError, ValueError):
        return None


async def _cache_set(expert_id: uuid.UUID, intervals: list[Interval]) -> None:
    payload = json.dumps([[item.starts_at.astimezone(UTC).isoformat(), item.ends_at.astimezone(UTC).isoformat()]
                          for item in intervals])
    try:
        await events._redis().set(_busy_key(expert_id), payload, ex=BUSY_TTL_SECONDS)
    except Exception:  # noqa: BLE001 - a cache miss only means the next read calls Google
        logger.warning("google calendar cache write failed", extra={"expert_id": str(expert_id)})


async def _error_get(expert_id: uuid.UUID) -> str | None:
    try:
        value = await events._redis().get(_error_key(expert_id))
    except Exception:  # noqa: BLE001 - no error shown is better than a failed Calendar
        return None
    return value.decode() if isinstance(value, bytes) else value


async def _error_set(expert_id: uuid.UUID, reason: str) -> None:
    try:
        await events._redis().set(_error_key(expert_id), reason, ex=BUSY_TTL_SECONDS)
    except Exception:  # noqa: BLE001 - best effort; the failed read already returned no times
        logger.warning("google calendar error not saved", extra={"expert_id": str(expert_id)})


async def _error_clear(expert_id: uuid.UUID) -> None:
    try:
        await events._redis().delete(_error_key(expert_id))
    except Exception:  # noqa: BLE001 - best effort; it expires by itself
        logger.warning("google calendar error not cleared", extra={"expert_id": str(expert_id)})


async def invalidate(expert_id: uuid.UUID) -> None:
    """Drop the busy cache (booking, cancel, connect, disconnect). The error,
    if any, stays until a read succeeds or the expert reconnects."""
    try:
        await events._redis().delete(_busy_key(expert_id))
    except Exception:  # noqa: BLE001 - the stale entry expires in 5 minutes anyway
        logger.warning("google calendar cache not invalidated", extra={"expert_id": str(expert_id)})


async def forget_error(expert_id: uuid.UUID) -> None:
    await _error_clear(expert_id)


def _has_calendar_scope(connection: GoogleConnection) -> bool:
    return bool(CALENDAR_SCOPES.intersection(connection.granted_scopes or []))


def _usable(connection: GoogleConnection | None, expert: Expert) -> bool:
    """Owner, status and scope, checked before every use (never call Google
    with a connection that isn't this expert's own active calendar grant)."""
    return (
        connection is not None
        and connection.user_id == expert.user_id
        and connection.status == GoogleConnectionStatus.ACTIVE
        and _has_calendar_scope(connection)
    )


async def connection_for(session: AsyncSession, expert: Expert) -> GoogleConnection | None:
    """The expert's selected Google account, if it exists and belongs to
    their user, while Google Calendar is on (EXPERT_GOOGLE_CALENDAR_ENABLED).
    Status and scope are checked separately (`_usable`)."""
    if expert.calendar_google_connection_id is None or not get_settings().app.expert_google_calendar_enabled:
        return None
    connection = await session.get(GoogleConnection, expert.calendar_google_connection_id)
    if connection is None or connection.user_id != expert.user_id:
        return None
    return connection


async def status(session: AsyncSession, expert: Expert) -> GoogleCalendarOut:
    """What Calendar shows: connected (this account), its email, and the last
    read's error, if any. A connection of another user is "not connected";
    a revoked or scope-less one is connected but asks to reconnect."""
    connection = await connection_for(session, expert)
    if connection is None:
        return GoogleCalendarOut()
    if connection.status != GoogleConnectionStatus.ACTIVE or not _has_calendar_scope(connection):
        return GoogleCalendarOut(connected=True, email=connection.google_email, error="reconnect")
    return GoogleCalendarOut(connected=True, email=connection.google_email, error=await _error_get(expert.id))


async def _zone_name(session: AsyncSession, expert: Expert) -> str:
    """The zone whose days an all-day event blocks: the availability's saved
    zone, else the expert user's, else UTC."""
    availability = await session.get(ExpertAvailability, expert.id)
    if availability is not None and valid_timezone(availability.timezone):
        return availability.timezone
    timezone = (await session.execute(select(User.timezone).where(User.id == expert.user_id))).scalar_one_or_none()
    return timezone if timezone and valid_timezone(timezone) else "UTC"


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def busy_from_events(events_list: list[dict[str, Any]], zone: ZoneInfo) -> list[Interval]:
    """The intervals Google events block, from a `events.list` page list.

    Skip cancelled and transparent events, working locations and birthdays,
    and events the expert declined. An all-day event blocks whole local days
    (out of office included)."""
    busy: list[Interval] = []
    for event in events_list:
        if event.get("status") == "cancelled" or event.get("transparency") == "transparent":
            continue
        if event.get("eventType") in _NON_BLOCKING_TYPES:
            continue
        me = next((a for a in event.get("attendees") or [] if a.get("self")), None)
        if me and me.get("responseStatus") == "declined":
            continue
        start, end = event.get("start") or {}, event.get("end") or {}
        starts_at = ends_at = None
        if start.get("dateTime") and end.get("dateTime"):
            starts_at, ends_at = _parse_dt(start["dateTime"]), _parse_dt(end["dateTime"])
        elif start.get("date") and end.get("date"):
            try:
                first, last = date.fromisoformat(start["date"]), date.fromisoformat(end["date"])
            except ValueError:
                continue
            starts_at = datetime.combine(first, time.min, tzinfo=zone)
            ends_at = datetime.combine(last, time.min, tzinfo=zone)
        if starts_at is not None and ends_at is not None and ends_at > starts_at:
            busy.append(Interval(starts_at, ends_at))
    return sorted(busy, key=lambda item: item.starts_at)


def _list_events_sync(connection: GoogleConnection, now: datetime) -> list[dict[str, Any]]:
    """Blocking Google read (call it in a worker thread): the primary
    calendar's events up to the furthest bookable day, all pages."""
    token = oauth_manager.refresh_access_token_sync(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes, raise_on_invalid_grant=True,
    )
    if token is None:
        raise RuntimeError("google token refresh failed")
    service = oauth_manager.build_service(connection, token["access_token"], "calendar", "v3")
    params: dict[str, Any] = {
        "calendarId": "primary",
        "timeMin": now.astimezone(UTC).isoformat(),
        "timeMax": (now + timedelta(days=HORIZON_DAYS)).astimezone(UTC).isoformat(),
        "singleEvents": True,
        "showDeleted": False,
        "maxResults": MAX_RESULTS,
    }
    found: list[dict[str, Any]] = []
    while True:
        page = service.events().list(**params).execute()
        found.extend(page.get("items") or [])
        page_token = page.get("nextPageToken")
        if not page_token:
            return found
        params["pageToken"] = page_token


def _fetch_busy_sync(connection: GoogleConnection, now: datetime, zone_name: str) -> list[Interval]:
    return busy_from_events(_list_events_sync(connection, now), ZoneInfo(zone_name))


async def list_events(connection: GoogleConnection, now: datetime) -> list[dict[str, Any]]:
    """The events themselves (the alerts compare them with the bookings). Raises
    on any failure: an alert must never be raised from a partial read."""
    return await google_call(connection, lambda: _list_events_sync(connection, now))


def usable(connection: GoogleConnection | None, expert: Expert) -> bool:
    return _usable(connection, expert)


async def prefetch_busy(
    session: AsyncSession, expert_id: uuid.UUID, now: datetime, *, cache_only: bool = False,
) -> Busy:
    """The busy intervals to pass to `free_slots`, read before any lock.

    Cache first (5 minutes). On a miss the Google read runs in a worker
    thread with a 5 second cap. A failure caches an empty result (so the
    locked revalidation never retries with the lock taken), marks the error
    for Calendar, and lets Wi keep offering times (D30). With `cache_only`
    (the revalidation under the lock) a miss means no intervals, never I/O."""
    expert = await session.get(Expert, expert_id)
    if expert is None:
        return Busy(connected=False, intervals=[])
    connection = await connection_for(session, expert)
    if connection is None:
        return Busy(connected=False, intervals=[])
    if not _usable(connection, expert):
        return Busy(connected=True, intervals=[])
    cached = await _cache_get(expert_id)
    if cached is not None:
        return Busy(connected=True, intervals=cached)
    if cache_only:
        return Busy(connected=True, intervals=[])
    try:
        zone_name = await _zone_name(session, expert)
        intervals = await google_call(connection, lambda: _fetch_busy_sync(connection, now, zone_name))
    except Exception as error:  # noqa: BLE001 - a failed read must not stop bookings
        logger.warning(
            "google calendar busy read failed", extra={"expert_id": str(expert_id), "error": type(error).__name__},
        )
        await _error_set(expert_id, "read_failed")
        await _cache_set(expert_id, [])
        return Busy(connected=True, intervals=[], read_ok=False)
    await _cache_set(expert_id, intervals)
    await _error_clear(expert_id)
    await _mark_read(expert_id, now)
    return Busy(connected=True, intervals=intervals)


async def _mark_read(expert_id: uuid.UUID, now: datetime) -> None:
    try:
        await events._redis().set(_read_at_key(expert_id), now.astimezone(UTC).isoformat(), ex=BUSY_TTL_SECONDS)
    except Exception:  # noqa: BLE001 - without it the next booking just reads Google again
        logger.warning("google calendar read time not saved", extra={"expert_id": str(expert_id)})


async def _read_recently(expert_id: uuid.UUID, now: datetime) -> bool:
    """A successful read in the last minute, and no failure since."""
    try:
        raw = await events._redis().get(_read_at_key(expert_id))
    except Exception:  # noqa: BLE001 - unknown age: read again
        return False
    if not raw or await _error_get(expert_id):
        return False
    try:
        at = datetime.fromisoformat(raw.decode() if isinstance(raw, bytes) else raw)
    except ValueError:
        return False
    return (now - at).total_seconds() <= FRESH_FOR_BOOKING_SECONDS


class CalendarUnreadable(Exception):
    """The expert's Google Calendar is connected but could not be read just now."""


async def busy_for_booking(session: AsyncSession, expert_id: uuid.UUID, now: datetime) -> list[Interval]:
    """What confirming a booking checks against, read BEFORE any lock is taken.

    Unlike offering times (D30), a booking is not confirmed blind: when the
    connected calendar can't be read, CalendarUnreadable. A read from the last
    minute is reused; a push from Google clears it sooner."""
    expert = await session.get(Expert, expert_id)
    connection = await connection_for(session, expert) if expert is not None else None
    if expert is None or connection is None:
        return []
    if not _usable(connection, expert):
        # Revoked or missing the calendar scope: not checked = not booked (owner, 2026-12-19).
        raise CalendarUnreadable
    if await _read_recently(expert_id, now):
        cached = await _cache_get(expert_id)
        if cached is not None:
            return cached
    await invalidate(expert_id)
    found = await prefetch_busy(session, expert_id, now)
    if not found.read_ok:
        raise CalendarUnreadable
    return found.intervals


async def busy_intervals(session: AsyncSession, expert_id: uuid.UUID, now: datetime) -> list[Interval]:
    return (await prefetch_busy(session, expert_id, now)).intervals


# ---------------------------------------------------------------- writing events

def _event_body(consultation: ExpertConsultation, title: str, description: str) -> dict[str, Any]:
    return {
        "id": event_id_for(consultation.id),
        "summary": title,
        "description": description,
        # Google shows the source as a link on the event: the nearest it has to a logo.
        "source": {"title": "Wi", "url": get_settings().app.public_link("/")},
        "start": {"dateTime": consultation.starts_at.astimezone(UTC).isoformat()},
        "end": {"dateTime": consultation.ends_at.astimezone(UTC).isoformat()},
        # A Meet link on the event (D37). requestId makes a retried insert ask for the same conference.
        "conferenceData": {
            "createRequest": {"requestId": str(consultation.id), "conferenceSolutionKey": {"type": "hangoutsMeet"}},
        },
    }


def event_id_for(consultation_id: uuid.UUID) -> str:
    """The Google event id of a consultation: fixed, so a second insert (a retry, or the
    recovery check racing the booking) is refused by Google instead of making a duplicate.
    Google ids use only a-v and 0-9 (so no "w" prefix); a UUID's hex fits."""
    return consultation_id.hex


def client_event_id_for(consultation_id: uuid.UUID) -> str:
    """The same call's event in the client's own calendar."""
    return consultation_id.hex + "c1"


def meet_url_of(event: dict[str, Any]) -> str | None:
    """The event's Google Meet link, only when it is a plain https://meet.google.com/ URL."""
    url = event.get("hangoutLink")
    if not url:
        entry_points = (event.get("conferenceData") or {}).get("entryPoints") or []
        url = next((e.get("uri") for e in entry_points if e.get("entryPointType") == "video"), None)
    if isinstance(url, str) and url.startswith(MEET_PREFIX) and len(url) <= MEET_URL_MAX:
        return url
    return None


@dataclass(frozen=True)
class CreatedEvent:
    event_id: str
    meet_url: str | None


def calendar_service(connection: GoogleConnection) -> Any:
    """Blocking: a fresh Calendar API client for this connection."""
    token = oauth_manager.refresh_access_token_sync(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes, raise_on_invalid_grant=True,
    )
    if token is None:
        raise RuntimeError("google token refresh failed")
    return oauth_manager.build_service(connection, token["access_token"], "calendar", "v3")


def _get_event_sync(connection: GoogleConnection, event_id: str) -> dict[str, Any] | None:
    try:
        event: dict[str, Any] = calendar_service(connection).events().get(
            calendarId="primary", eventId=event_id).execute()
        return event
    except HttpError as error:
        if error.resp is not None and error.resp.status in _GONE_STATUSES:
            return None
        raise


async def get_event(connection: GoogleConnection, event_id: str) -> dict[str, Any] | None:
    """One event, or None when it is gone. Raises on any other failure."""
    return await google_call(connection, lambda: _get_event_sync(connection, event_id))


async def restore_event(consultation_id: uuid.UUID) -> bool:
    """Put a booked call's event back: at its booked time if it was moved (the
    Meet link stays), or as a new event if it was deleted."""
    async with db_manager.session() as session:
        consultation = await session.get(ExpertConsultation, consultation_id)
        if consultation is None or consultation.status != "booked" or not consultation.google_event_id:
            return False
        expert = await session.get(Expert, consultation.expert_id)
        connection = await connection_for(session, expert) if expert is not None else None
        if expert is None or connection is None or not _usable(connection, expert):
            return False
        event_id = consultation.google_event_id
        times = {
            "start": {"dateTime": consultation.starts_at.astimezone(UTC).isoformat()},
            "end": {"dateTime": consultation.ends_at.astimezone(UTC).isoformat()},
        }
    try:
        event = await get_event(connection, event_id)
        if event is not None and event.get("status") != "cancelled":
            await google_call(connection,
                lambda: calendar_service(connection).events().patch(
                    calendarId="primary", eventId=event_id, body=times).execute(),
            )
            return True
    except Exception as error:  # noqa: BLE001 - the alert stays and the expert can try again
        logger.warning("google calendar event restore failed", extra={"error": type(error).__name__})
        return False
    async with db_manager.session() as session:
        row = await session.get(ExpertConsultation, consultation_id)
        if row is None:
            return False
        # Same fixed id: Google brings the deleted event back (with its Meet room).
        row.google_event_id = None
    try:
        return await create_event_for_consultation(consultation_id) != "skipped"
    except Exception as error:  # noqa: BLE001 - the alert stays and the expert can try again
        logger.warning("google calendar event re-create failed", extra={"error": type(error).__name__})
        return False


def _insert_event_sync(connection: GoogleConnection, body: dict[str, Any]) -> CreatedEvent:
    token = oauth_manager.refresh_access_token_sync(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes, raise_on_invalid_grant=True,
    )
    if token is None:
        raise RuntimeError("google token refresh failed")
    service = oauth_manager.build_service(connection, token["access_token"], "calendar", "v3")
    events_api = service.events()
    try:
        created = events_api.insert(calendarId="primary", body=body, conferenceDataVersion=1).execute()
    except HttpError as error:
        if error.resp is None or error.resp.status != 409:  # noqa: PLR2004 - "already exists"
            raise
        # Made already (by the other path), or deleted by the expert: Google keeps a deleted
        # event's id, so bring it back at the booked time instead of making a second one.
        created = events_api.get(calendarId="primary", eventId=body["id"]).execute()
        if created.get("status") == "cancelled":
            created = events_api.patch(calendarId="primary", eventId=body["id"], body={
                "status": "confirmed", "start": body["start"], "end": body["end"],
            }).execute()
    event_id = created.get("id")
    if not event_id:
        raise RuntimeError("google returned no event id")
    meet_url = meet_url_of(created)
    if meet_url is None and (created.get("conferenceData") or {}).get("createRequest"):
        # The conference can still be pending right after the insert: read the event once more.
        meet_url = meet_url_of(events_api.get(calendarId="primary", eventId=event_id).execute())
    return CreatedEvent(event_id=str(event_id), meet_url=meet_url)


def _delete_event_sync(connection: GoogleConnection, event_id: str) -> bool:
    """True when the event is gone (deleted now, or already 404/410)."""
    token = oauth_manager.refresh_access_token_sync(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes, raise_on_invalid_grant=True,
    )
    if token is None:
        raise RuntimeError("google token refresh failed")
    service = oauth_manager.build_service(connection, token["access_token"], "calendar", "v3")
    try:
        service.events().delete(calendarId="primary", eventId=event_id).execute()
    except HttpError as error:
        status = error.resp.status if error.resp is not None else None
        if status in _GONE_STATUSES:
            return True
        raise
    return True


_Result = TypeVar("_Result")


async def google_call(connection: GoogleConnection, operation: Callable[[], _Result]) -> _Result:
    """Bound blocking SDK calls. Only a rejected current grant requires reconnection."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(operation), timeout=GOOGLE_TIMEOUT_SECONDS)
    except InvalidGoogleGrant:
        await mark_invalid_grant(connection.id, connection.encrypted_refresh_token)
        raise


async def create_event_for_consultation(consultation_id: uuid.UUID) -> str:
    """The call in the expert's calendar. "skipped" when the call isn't booked or the
    expert has no usable calendar, else the event id; raises when Google fails.
    Saves the Meet link when Google returned it already (jobs.meet_link otherwise).
    No Google call happens with a row locked."""
    await details.ensure_title(consultation_id)
    async with db_manager.session() as session:
        consultation = await session.get(ExpertConsultation, consultation_id)
        if consultation is None or consultation.status != "booked":
            return "skipped"
        if consultation.google_event_id:
            return consultation.google_event_id
        expert = await session.get(Expert, consultation.expert_id)
        connection = await connection_for(session, expert) if expert is not None else None
        if expert is None or connection is None or not _usable(connection, expert):
            return "skipped"
        title, description = details.expert_event(await details.load(session, consultation), consultation.meet_url)
        body = _event_body(consultation, title, description)
    created: CreatedEvent = await google_call(connection, lambda: _insert_event_sync(connection, body))

    still_booked = False
    meet_sent: tuple[ExpertChat, ExpertChatMessage] | None = None
    async with db_manager.session() as session:
        row = (await session.execute(
            select(ExpertConsultation).where(ExpertConsultation.id == consultation_id).with_for_update()
        )).scalar_one_or_none()
        if row is not None and row.status == "booked":
            row.google_event_id = created.event_id
            still_booked = True
            if created.meet_url and row.meet_url is None:
                row.meet_url = created.meet_url
                meet_sent = await _send_meet_link(session, row)
        await session.flush()
    if meet_sent is not None:
        await hooks.notify_saved(meet_sent[0], [meet_sent[1]])
    if not still_booked:
        # Canceled (or deleted) while Google was creating it: no orphan event.
        try:
            await google_call(connection, lambda: _delete_event_sync(connection, created.event_id))
        except Exception:  # noqa: BLE001 - the cancel's own delete job tries again
            logger.warning("orphan calendar event not deleted", extra={"consultation_id": str(consultation_id)})
        return "skipped"
    return created.event_id


async def read_meet_url(consultation_id: uuid.UUID) -> str | None:
    """Ask Google again for an event's Meet link (it can be pending at first)."""
    async with db_manager.session() as session:
        consultation = await session.get(ExpertConsultation, consultation_id)
        expert = await session.get(Expert, consultation.expert_id) if consultation else None
        connection = await connection_for(session, expert) if expert is not None else None
        if consultation is None or expert is None or not consultation.google_event_id \
                or connection is None or not _usable(connection, expert):
            return None
        event_id = consultation.google_event_id
    event = await get_event(connection, event_id)
    return meet_url_of(event) if event else None


async def save_meet_url(consultation_id: uuid.UUID, url: str) -> None:
    meet_sent = None
    async with db_manager.session() as session:
        row = (await session.execute(
            select(ExpertConsultation).where(ExpertConsultation.id == consultation_id).with_for_update()
        )).scalar_one_or_none()
        if row is not None and row.status == "booked" and row.meet_url is None:
            row.meet_url = url
            meet_sent = await _send_meet_link(session, row)
    if meet_sent is not None:
        await hooks.notify_saved(meet_sent[0], [meet_sent[1]])


async def refresh_event_texts(consultation_id: uuid.UUID) -> None:
    """Rewrite both events' bodies (after the Meet link arrived). Raises on failure."""
    async with db_manager.session() as session:
        consultation = await session.get(ExpertConsultation, consultation_id)
        if consultation is None or consultation.status != "booked":
            return
        found = await details.load(session, consultation)
        expert = await session.get(Expert, consultation.expert_id)
        expert_conn = await connection_for(session, expert) if expert is not None else None
        client_conn = await client_connection(session, consultation.user_id)
        expert_event, client_event = consultation.google_event_id, consultation.client_google_event_id
        expert_text = details.expert_event(found, consultation.meet_url)[1]
        client_text = details.client_event(found, consultation.meet_url)[1]
    if expert_event and expert_conn is not None and expert is not None and _usable(expert_conn, expert):
        await google_call(expert_conn, lambda: _patch_sync(expert_conn, expert_event, {"description": expert_text}))
    if client_event and client_conn is not None:
        await google_call(client_conn, lambda: _patch_sync(client_conn, client_event, {"description": client_text}))


MEET_MESSAGE = "Your consultation has a Google Meet room. The Join button opens 10 minutes before the start."


async def _send_meet_link(
    session: AsyncSession, consultation: ExpertConsultation,
) -> tuple[ExpertChat, ExpertChatMessage] | None:
    """Tell the consultation's chat that the Meet room exists (the user is not
    a guest of the event). The link itself is never in the message: the front
    asks the backend for its state (D41). The caller commits, then runs the
    chat hook."""
    if consultation.chat_id is None:
        return None
    chat = (await session.execute(
        select(ExpertChat).where(ExpertChat.id == consultation.chat_id).with_for_update()
    )).scalar_one_or_none()
    if chat is None:
        return None
    message = actions.new_message(
        chat.id, sender="system", kind="text", body=MEET_MESSAGE,
        meta={"consultation_id": str(consultation.id), "event": "meet"},
    )
    await actions.save_messages(session, [message])
    chat.last_message_at = max(chat.last_message_at, message.created_at)
    return chat, message


def _patch_sync(connection: GoogleConnection, event_id: str, body: dict[str, Any], calendar: str = "primary") -> bool:
    calendar_service(connection).events().patch(calendarId=calendar, eventId=event_id, body=body).execute()
    return True


async def client_connection(session: AsyncSession, user_id: uuid.UUID) -> GoogleConnection | None:
    """The client's own Google account with Calendar access, if they connected one to Wi."""
    rows = (await session.execute(
        select(GoogleConnection).where(GoogleConnection.user_id == user_id,
                                       GoogleConnection.status == GoogleConnectionStatus.ACTIVE)
        .order_by(GoogleConnection.updated_at.desc()))).scalars()
    return next((c for c in rows if _has_calendar_scope(c)), None)


async def create_client_event(consultation_id: uuid.UUID) -> str:
    """The call in the client's own Google Calendar. "skipped" when the call isn't
    booked or the client connected no calendar, else the event id; raises when
    Google fails."""
    await details.ensure_title(consultation_id)
    async with db_manager.session() as session:
        consultation = await session.get(ExpertConsultation, consultation_id)
        if consultation is None or consultation.status != "booked":
            return "skipped"
        if consultation.client_google_event_id:
            return consultation.client_google_event_id
        if not get_settings().app.expert_google_calendar_enabled:
            return "skipped"
        connection = await client_connection(session, consultation.user_id)
        if connection is None:
            return "skipped"
        title, description = details.client_event(await details.load(session, consultation), consultation.meet_url)
        body = {
            "id": client_event_id_for(consultation_id), "summary": title, "description": description,
            "source": {"title": "Wi", "url": get_settings().app.public_link("/")},
            "start": {"dateTime": consultation.starts_at.astimezone(UTC).isoformat()},
            "end": {"dateTime": consultation.ends_at.astimezone(UTC).isoformat()},
        }
    created: CreatedEvent = await google_call(connection, lambda: _insert_event_sync(connection, body))
    async with db_manager.session() as session:
        row = (await session.execute(
            select(ExpertConsultation).where(ExpertConsultation.id == consultation_id).with_for_update()
        )).scalar_one_or_none()
        if row is not None and row.status == "booked":
            row.client_google_event_id = created.event_id
            return created.event_id
    try:  # canceled meanwhile: take it back out
        await google_call(connection, lambda: _delete_event_sync(connection, created.event_id))
    except Exception:  # noqa: BLE001 - the cancel's own delete job tries again
        logger.warning("orphan client event not deleted", extra={"consultation_id": str(consultation_id)})
    return "skipped"


async def delete_client_event(consultation_id: uuid.UUID) -> str:
    """Remove the call from the client's calendar and forget the id. Raises on failure."""
    async with db_manager.session() as session:
        consultation = await session.get(ExpertConsultation, consultation_id)
        if consultation is None:
            return "skipped"
        connection = await client_connection(session, consultation.user_id)
        # The saved id, or the fixed one: an event made while the cancel happened was never saved.
        event_id = consultation.client_google_event_id or client_event_id_for(consultation_id)
    if connection is None:
        return "skipped"
    await google_call(connection, lambda: _delete_event_sync(connection, event_id))
    async with db_manager.session() as session:
        row = (await session.execute(
            select(ExpertConsultation).where(ExpertConsultation.id == consultation_id).with_for_update()
        )).scalar_one_or_none()
        if row is not None and row.client_google_event_id == event_id:
            row.client_google_event_id = None
    return "done"


async def delete_event_for_consultation(consultation_id: uuid.UUID) -> str:
    """After a cancel: delete the expert's event (404/410 = already gone) and forget
    the id. Raises on failure."""
    async with db_manager.session() as session:
        consultation = await session.get(ExpertConsultation, consultation_id)
        if consultation is None:
            return "skipped"
        expert = await session.get(Expert, consultation.expert_id)
        connection = await connection_for(session, expert) if expert is not None else None
        if expert is None or connection is None or not _usable(connection, expert):
            return "skipped"
        # The saved id, or the fixed one: an event made while the cancel happened was never saved.
        event_id = consultation.google_event_id or event_id_for(consultation_id)
    await google_call(connection, lambda: _delete_event_sync(connection, event_id))
    async with db_manager.session() as session:
        row = (await session.execute(
            select(ExpertConsultation).where(ExpertConsultation.id == consultation_id).with_for_update()
        )).scalar_one_or_none()
        if row is not None and row.google_event_id == event_id:
            row.google_event_id = None
    return "done"


def zone_or_utc(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name) if name else ZoneInfo("UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")
