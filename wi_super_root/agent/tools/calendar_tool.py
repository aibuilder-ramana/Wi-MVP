"""Calendar tool - live read, plus write actions (create event) gated
behind an explicit draft/confirm handshake. Fully independent from
email_tool.py - see that module's docstring for why these are two
separate tools rather than one combined module.
"""
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_common.db.models import PendingActionStatus
from wi_common.db.session import db_manager
from wi_super_root.config import get_settings
from wi_super_root.drafts.pending import create_pending_action, other_write_kinds, resolve_pending
from wi_super_root.user.connections.google import authed_service, not_connected_message
from wi_super_root.user.timezone import stored_timezone

_KIND = "create_event"
_OTHER_KINDS = other_write_kinds(_KIND)
_UPDATE_KIND = "update_event"
_OTHER_UPDATE_KINDS = other_write_kinds(_UPDATE_KIND)
_DELETE_KIND = "delete_event"
_OTHER_DELETE_KINDS = other_write_kinds(_DELETE_KIND)
_RSVP_KIND = "respond_event"
_OTHER_RSVP_KINDS = other_write_kinds(_RSVP_KIND)


@tool(response_format="content_and_artifact")
async def get_upcoming_events(config: RunnableConfig, max_results: int = 10) -> tuple[str, dict[str, Any] | None]:
    """Get the user's upcoming calendar events directly from Google
    Calendar, live - use for "what's on my calendar" style questions about
    the near future.
    """
    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "calendar", "v3")
    if service is None:
        return await not_connected_message(user_id, connection)
    now = datetime.now(UTC).isoformat()
    results = service.events().list(
        calendarId="primary", timeMin=now, maxResults=max_results,
        singleEvents=True, orderBy="startTime",
    ).execute()
    events = results.get("items", [])
    lines = []
    for event in events:
        start = event.get("start", {}).get("dateTime", event.get("start", {}).get("date", "?"))
        lines.append(f"- {event.get('summary', '(no title)')} at {start}")
    return ("\n".join(lines) if lines else "No upcoming events found."), None


@tool
async def draft_create_event(  # noqa: PLR0913 - LangChain @tool: the parameters are the tool schema the model fills
    summary: str,
    start_iso: str,
    end_iso: str,
    config: RunnableConfig,
    attendees: list[str] | None = None,
    location: str = "",
) -> str:
    """Draft a calendar event. This does NOT create it - it only prepares
    a draft and asks the user to confirm. start_iso/end_iso must be ISO
    8601 datetimes INCLUDING a UTC offset (e.g. "2026-10-20T15:00:00-07:00"
    or "...Z") - a naive datetime with no offset is rejected (see below),
    since Google Calendar's API itself rejects it later with a much less
    actionable error. Only call confirm_create_event after the user has
    explicitly confirmed in their very next message.
    """
    user_id = config["configurable"]["user_id"]
    try:
        start_has_offset = datetime.fromisoformat(start_iso).tzinfo is not None
        end_has_offset = datetime.fromisoformat(end_iso).tzinfo is not None
    except ValueError:
        return "start_iso/end_iso must be valid ISO 8601 datetimes."
    if not (start_has_offset and end_has_offset):
        return "start_iso/end_iso must include a UTC offset (e.g. -07:00 or Z) - retry with one, don't ask the user."

    ttl = get_settings().agent.pending_action_ttl_minutes
    await create_pending_action(user_id, _KIND, {
        "summary": summary, "start_iso": start_iso, "end_iso": end_iso,
        "attendees": attendees or [], "location": location,
    }, ttl)
    attendee_note = f", with {', '.join(attendees)}" if attendees else ""
    return (
        f"Draft ready - {summary} from {start_iso} to {end_iso}{attendee_note}.\n"
        f"Reply 'yes' to create it, or tell me what to change."
    )


@tool(response_format="content_and_artifact")
async def confirm_create_event(config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, create it, go ahead) to an event you just drafted with
    draft_create_event. Actually creates the real calendar event.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _KIND, _OTHER_KINDS, "calendar event", "email", "confirm", check_expiry=True,
        )
        if isinstance(action, str):
            return action, None

        service, connection = await authed_service(user_id, "calendar", "v3")
        if service is None:
            return await not_connected_message(user_id, connection)

        payload = action.payload
        event = {
            "summary": payload["summary"],
            "start": {"dateTime": payload["start_iso"]},
            "end": {"dateTime": payload["end_iso"]},
            "location": payload.get("location", ""),
        }
        if payload.get("attendees"):
            event["attendees"] = [{"email": a} for a in payload["attendees"]]
        created = service.events().insert(calendarId="primary", body=event).execute()

        action.status = PendingActionStatus.EXECUTED
        action.executed_result = {"event_id": created.get("id")}
        await session.commit()
    return f"Created the event: {action.payload['summary']}.", None


@tool
async def cancel_create_event(config: RunnableConfig) -> str:
    """Call this when the user declines or cancels a drafted event (no,
    cancel, don't create it)."""
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _KIND, _OTHER_KINDS, "calendar event", "email", "cancel", check_expiry=False,
        )
        if isinstance(action, str):
            return action
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the event was not created."


async def _find_single_event(service: Any, query: str) -> dict[str, Any] | str:
    """Looks up upcoming events matching free text (summary, location,
    attendees - whatever Calendar's own `q` search matches), the same
    live lookup get_upcoming_events does, restricted to one event.
    Returns the event on an unambiguous match, or the message to send
    instead when there is none or more than one.
    """
    now = datetime.now(UTC).isoformat()
    results = service.events().list(
        calendarId="primary", q=query, timeMin=now, maxResults=5,
        singleEvents=True, orderBy="startTime",
    ).execute()
    items: list[dict[str, Any]] = results.get("items", [])
    if not items:
        return f"Couldn't find an upcoming event matching \"{query}\". Try get_upcoming_events to see what's there."
    if len(items) > 1:
        return f"More than one upcoming event matches \"{query}\" - ask the user which one they mean."
    return items[0]


def same_day_at(event: dict[str, Any], hhmm: str) -> tuple[str, str] | None:
    """(start, end) ISO strings for the event moved to hhmm on its OWN date,
    in its own offset, keeping its length. None for an all-day event or a
    bad time."""
    try:
        hour, minute = (int(part) for part in hhmm.strip().split(":"))
        start = datetime.fromisoformat((event.get("start") or {})["dateTime"].replace("Z", "+00:00"))
        end = datetime.fromisoformat((event.get("end") or {})["dateTime"].replace("Z", "+00:00"))
        new_start = start.replace(hour=hour, minute=minute, second=0, microsecond=0)
    except (KeyError, TypeError, ValueError):
        return None
    return new_start.isoformat(), (new_start + (end - start)).isoformat()


def _event_start(event: dict[str, Any]) -> str:
    start: str = event.get("start", {}).get("dateTime", event.get("start", {}).get("date", "?"))
    return start


def _event_end(event: dict[str, Any]) -> str:
    end: str = event.get("end", {}).get("dateTime", event.get("end", {}).get("date", "?"))
    return end


def _offset_error(new_start_iso: str | None, new_end_iso: str | None) -> str | None:
    """Why a given new start/end is unusable (not ISO 8601, or no UTC offset), else None."""
    for value, label in ((new_start_iso, "new_start_iso"), (new_end_iso, "new_end_iso")):
        if value is None:
            continue
        try:
            has_offset = datetime.fromisoformat(value).tzinfo is not None
        except ValueError:
            return f"{label} must be a valid ISO 8601 datetime."
        if not has_offset:
            return f"{label} must include a UTC offset (e.g. -07:00 or Z) - retry with one, don't ask the user."
    return None


def _changes_text(new_summary: str | None, new_start_iso: str | None, new_end_iso: str | None, new_location: str | None) -> str:
    change_lines = []
    if new_summary:
        change_lines.append(f"title to \"{new_summary}\"")
    if new_start_iso:
        change_lines.append(f"start to {new_start_iso}")
    if new_end_iso:
        change_lines.append(f"end to {new_end_iso}")
    if new_location:
        change_lines.append(f"location to \"{new_location}\"")
    return ", ".join(change_lines) if change_lines else "no changes given - ask the user what to change"


@tool(response_format="content_and_artifact")
async def draft_update_event(  # noqa: PLR0913 - LangChain @tool: the parameters are the tool schema the model fills
    event_query: str,
    config: RunnableConfig,
    new_summary: str | None = None,
    new_start_iso: str | None = None,
    new_end_iso: str | None = None,
    new_location: str | None = None,
    new_start_time: str | None = None,
) -> tuple[str, dict[str, Any] | None]:
    """Draft a change to an EXISTING calendar event already on the user's
    calendar - reschedule, rename, move location, or any combination.
    This does NOT change it yet - it looks the event up and asks the
    user to confirm. Use this, not draft_create_event, whenever the user
    is referring to something already on their calendar rather than
    something new ("move my 3pm to 4pm", "rename the dentist appointment
    to Dr. Lee").

    event_query is free text identifying the event - title words,
    attendee, location, whatever the user said - NOT an event ID; it's
    looked up live the same way get_upcoming_events lists things, among
    upcoming events only. Only pass the field(s) actually changing, leave
    the rest None. new_start_iso/new_end_iso, if given, must be ISO 8601
    datetimes INCLUDING a UTC offset, same rule as draft_create_event.
    When ONLY the time changes ("move my 3pm to 4pm", "push the standup to
    10:30"), pass new_start_time as "HH:MM" (24h) instead and leave
    new_start_iso/new_end_iso empty: the event keeps its own date and
    length - never guess the date yourself.
    Only call confirm_update_event after the user has explicitly
    confirmed in their very next message.
    """
    user_id = config["configurable"]["user_id"]
    offset_error = _offset_error(new_start_iso, new_end_iso)
    if offset_error:
        return offset_error, None

    service, connection = await authed_service(user_id, "calendar", "v3")
    if service is None:
        return await not_connected_message(user_id, connection)
    event = await _find_single_event(service, event_query)
    if isinstance(event, str):
        return event, None

    if new_start_time and not new_start_iso:
        moved = same_day_at(event, new_start_time)
        if moved is None:
            return "new_start_time must be HH:MM (24h), and only works for an event with a set time - retry, don't ask the user.", None
        new_start_iso, moved_end = moved
        new_end_iso = new_end_iso or moved_end

    ttl = get_settings().agent.pending_action_ttl_minutes
    await create_pending_action(user_id, _UPDATE_KIND, {
        "event_id": event["id"],
        "summary": new_summary or event.get("summary", "(no title)"),
        "start_iso": new_start_iso or _event_start(event),
        "end_iso": new_end_iso or _event_end(event),
        "changes": {
            "summary": new_summary, "start_iso": new_start_iso,
            "end_iso": new_end_iso, "location": new_location,
        },
    }, ttl)
    changes_text = _changes_text(new_summary, new_start_iso, new_end_iso, new_location)
    return (
        f"Found \"{event.get('summary', '(no title)')}\" at {_event_start(event)}. "
        f"Change {changes_text}.\nReply 'yes' to update it, or tell me what to change."
    ), None


@tool(response_format="content_and_artifact")
async def confirm_update_event(config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, update it, go ahead) to a change you just drafted with
    draft_update_event. Actually applies the change to the real calendar
    event.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _UPDATE_KIND, _OTHER_UPDATE_KINDS, "calendar event change", "pending item", "confirm", check_expiry=True,
        )
        if isinstance(action, str):
            return action, None

        service, connection = await authed_service(user_id, "calendar", "v3")
        if service is None:
            return await not_connected_message(user_id, connection)

        changes = action.payload["changes"]
        body = {}
        if changes.get("summary"):
            body["summary"] = changes["summary"]
        if changes.get("start_iso"):
            body["start"] = {"dateTime": changes["start_iso"]}
        if changes.get("end_iso"):
            body["end"] = {"dateTime": changes["end_iso"]}
        if changes.get("location"):
            body["location"] = changes["location"]
        updated = service.events().patch(
            calendarId="primary", eventId=action.payload["event_id"], body=body,
        ).execute()

        action.status = PendingActionStatus.EXECUTED
        action.executed_result = {"event_id": updated.get("id")}
        await session.commit()
    return f"Updated the event: {updated.get('summary', action.payload['summary'])}.", None


@tool
async def cancel_update_event(config: RunnableConfig) -> str:
    """Call this when the user declines or cancels a drafted calendar
    change (no, cancel, don't change it)."""
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _UPDATE_KIND, _OTHER_UPDATE_KINDS, "calendar event change", "pending item", "cancel", check_expiry=False,
        )
        if isinstance(action, str):
            return action
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the event was not changed."


@tool(response_format="content_and_artifact")
async def draft_delete_event(event_query: str, config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Draft the deletion of an EXISTING calendar event already on the
    user's calendar. This does NOT delete it yet - it looks the event up
    and asks the user to confirm. event_query is free text identifying
    the event - title words, attendee, location, whatever the user said
    - NOT an event ID; it's looked up live among upcoming events only.
    Only call confirm_delete_event after the user has explicitly
    confirmed in their very next message.
    """
    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "calendar", "v3")
    if service is None:
        return await not_connected_message(user_id, connection)
    event = await _find_single_event(service, event_query)
    if isinstance(event, str):
        return event, None

    ttl = get_settings().agent.pending_action_ttl_minutes
    await create_pending_action(user_id, _DELETE_KIND, {
        "event_id": event["id"],
        "summary": event.get("summary", "(no title)"),
        "start_iso": _event_start(event),
        "end_iso": _event_end(event),
    }, ttl)
    return (
        f"Found \"{event.get('summary', '(no title)')}\" at {_event_start(event)}. "
        f"Reply 'yes' to delete it, or 'no' to keep it."
    ), None


@tool(response_format="content_and_artifact")
async def confirm_delete_event(config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, delete it, go ahead) to a deletion you just drafted with
    draft_delete_event. Actually deletes the real calendar event.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _DELETE_KIND, _OTHER_DELETE_KINDS, "calendar event deletion", "pending item", "confirm", check_expiry=True,
        )
        if isinstance(action, str):
            return action, None

        service, connection = await authed_service(user_id, "calendar", "v3")
        if service is None:
            return await not_connected_message(user_id, connection)

        service.events().delete(calendarId="primary", eventId=action.payload["event_id"]).execute()

        action.status = PendingActionStatus.EXECUTED
        action.executed_result = {"event_id": action.payload["event_id"]}
        await session.commit()
    return f"Deleted the event: {action.payload['summary']}.", None


@tool
async def cancel_delete_event(config: RunnableConfig) -> str:
    """Call this when the user declines or cancels a drafted deletion (no,
    don't delete it, keep it)."""
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _DELETE_KIND, _OTHER_DELETE_KINDS, "calendar event deletion", "pending item", "cancel", check_expiry=False,
        )
        if isinstance(action, str):
            return action
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the event was not deleted."


# --------------------------------------------------------------- free slots

_MAX_SLOT_DAYS = 14
# Events that don't block time: Google's working-location markers and
# birthdays. Everything else blocks unless it is marked "free"
# (transparent) or the user declined it.
_NON_BLOCKING_TYPES = {"workingLocation", "birthday"}


def _parse_dt(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def busy_intervals(events: list[dict[str, Any]], tz: ZoneInfo) -> list[tuple[datetime, datetime]]:
    """The time each event blocks, as aware datetimes. An all-day event
    that isn't marked free (e.g. out of office) blocks its whole days."""
    busy = []
    for event in events:
        if event.get("status") == "cancelled" or event.get("transparency") == "transparent":
            continue
        if event.get("eventType") in _NON_BLOCKING_TYPES:
            continue
        me = next((a for a in event.get("attendees") or [] if a.get("self")), None)
        if me and me.get("responseStatus") == "declined":
            continue
        start, end = event.get("start") or {}, event.get("end") or {}
        if start.get("dateTime") and end.get("dateTime"):
            s, e = _parse_dt(start["dateTime"]), _parse_dt(end["dateTime"])
        elif start.get("date") and end.get("date"):
            s = datetime.combine(date.fromisoformat(start["date"]), time.min, tz)
            e = datetime.combine(date.fromisoformat(end["date"]), time.min, tz)
        else:
            continue
        if s and e and e > s:
            busy.append((s, e))
    return sorted(busy)


def free_windows(  # noqa: PLR0913 - busy list plus one day's working-hours window; tests call it positionally
    busy: list[tuple[datetime, datetime]], first_day: date, last_day: date, tz: ZoneInfo,
    day_start: int, day_end: int, duration: timedelta, now: datetime,
) -> list[tuple[datetime, datetime]]:
    """Free stretches of at least `duration` inside working hours on each
    day, never in the past. Stretches are kept whole ("10:00-12:30"), not
    cut into slots."""
    windows = []
    day = first_day
    while day <= last_day:
        open_at = max(datetime.combine(day, time(day_start), tz), now)
        close_at = datetime.combine(day, time(day_end), tz)
        cursor = open_at
        for s, e in busy:
            if e <= cursor or s >= close_at:
                continue
            if s - cursor >= duration:
                windows.append((cursor, s))
            cursor = max(cursor, e)
        if close_at - cursor >= duration:
            windows.append((cursor, close_at))
        day += timedelta(days=1)
    return windows


def format_windows(windows: list[tuple[datetime, datetime]], tz_name: str) -> str:
    if not windows:
        return "No free time of that length in that range."
    lines, current = [], None
    for s, e in windows:
        label = s.strftime("%a %d %b")
        span = f"{s.strftime('%H:%M')}-{e.strftime('%H:%M')}"
        if label != current:
            lines.append(f"- {label}: {span}")
            current = label
        else:
            lines[-1] += f", {span}"
    return f"Free times ({tz_name}):\n" + "\n".join(lines)


@tool(response_format="content_and_artifact")
async def find_free_slots(  # noqa: PLR0913 - LangChain @tool: the parameters are the tool schema the model fills
    start_date: str,
    end_date: str,
    config: RunnableConfig,
    duration_minutes: int = 30,
    day_start_hour: int = 9,
    day_end_hour: int = 18,
) -> tuple[str, dict[str, Any] | None]:
    """Find when the user is free, from their own Google Calendar - for
    "when am I free tomorrow", "find me an hour this week", "when could I
    meet Ravi on Thursday". Read-only: it books nothing. Only the user's
    own calendar is checked; other people's availability can't be seen,
    so offer the user's free times for them to propose.

    start_date/end_date are YYYY-MM-DD in the user's calendar time zone
    (same day twice for a single day; at most 14 days). duration_minutes
    is the length needed. day_start_hour/day_end_hour bound the working
    day (24h clock, default 9 to 18) - widen them only if the user asks
    for early or late times. To book one of the times, use
    draft_create_event.
    """
    try:
        first_day, last_day = date.fromisoformat(start_date), date.fromisoformat(end_date)
    except ValueError:
        return "start_date/end_date must be YYYY-MM-DD.", None
    if last_day < first_day:
        first_day, last_day = last_day, first_day
    last_day = min(last_day, first_day + timedelta(days=_MAX_SLOT_DAYS - 1))
    if not (0 <= day_start_hour < day_end_hour <= 24) or duration_minutes <= 0:
        return "Working hours or duration don't make sense - retry with day_start_hour < day_end_hour and a positive duration.", None
    day_end_hour = min(day_end_hour, 23)

    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "calendar", "v3")
    if service is None:
        return await not_connected_message(user_id, connection)

    # The user's own zone if they set one, else the calendar's (part of
    # every events.list answer).
    tz_name = await stored_timezone(user_id)
    if not tz_name:
        probe = service.events().list(calendarId="primary", maxResults=1).execute()
        tz_name = probe.get("timeZone") or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz, tz_name = ZoneInfo("UTC"), "UTC"
    range_start = datetime.combine(first_day, time.min, tz)
    range_end = datetime.combine(last_day + timedelta(days=1), time.min, tz)
    events, page_token = [], None
    while True:
        page = service.events().list(
            calendarId="primary", timeMin=range_start.isoformat(), timeMax=range_end.isoformat(),
            singleEvents=True, orderBy="startTime", maxResults=250, pageToken=page_token,
        ).execute()
        events.extend(page.get("items", []))
        page_token = page.get("nextPageToken")
        if not page_token:
            break

    windows = free_windows(
        busy_intervals(events, tz), first_day, last_day, tz, day_start_hour, day_end_hour,
        timedelta(minutes=duration_minutes), datetime.now(tz),
    )
    return format_windows(windows, tz_name), None


# ------------------------------------------------------------ invite replies

_RESPONSE_WORDS = {"accepted": "accept", "declined": "decline", "tentative": "reply maybe to"}


def with_own_response(attendees: list[dict[str, Any]], response: str) -> list[dict[str, Any]] | None:
    """The attendee list with the user's own entry set to `response`, or
    None when the user isn't on it."""
    if not any(a.get("self") for a in attendees):
        return None
    return [{**a, "responseStatus": response} if a.get("self") else a for a in attendees]


@tool(response_format="content_and_artifact")
async def draft_respond_to_invite(
    event_query: str, response: Literal["accepted", "declined", "tentative"], config: RunnableConfig,
) -> tuple[str, dict[str, Any] | None]:
    """Draft the user's answer to a calendar invite someone else sent -
    accept, decline, or maybe (tentative). This does NOT answer yet - it
    looks the invite up and asks the user to confirm. event_query is free
    text identifying the event (title words, organizer, location), looked
    up live among upcoming events. Only call confirm_respond_to_invite
    after the user has explicitly confirmed in their very next message.
    For the user's OWN events use draft_update_event / draft_delete_event.
    """
    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "calendar", "v3")
    if service is None:
        return await not_connected_message(user_id, connection)
    event = await _find_single_event(service, event_query)
    if isinstance(event, str):
        return event, None
    if (event.get("organizer") or {}).get("self") or with_own_response(event.get("attendees") or [], response) is None:
        return "That's the user's own event, not an invite from someone else - nothing to accept or decline.", None

    ttl = get_settings().agent.pending_action_ttl_minutes
    await create_pending_action(user_id, _RSVP_KIND, {
        "event_id": event["id"], "summary": event.get("summary", "(no title)"),
        "start_iso": _event_start(event), "end_iso": _event_end(event), "response": response,
    }, ttl)
    organizer = (event.get("organizer") or {}).get("email", "the organizer")
    return (
        f"Found \"{event.get('summary', '(no title)')}\" at {_event_start(event)}, from {organizer}. "
        f"Reply 'yes' to {_RESPONSE_WORDS[response]} it, or 'no' to leave it as it is."
    ), None


@tool(response_format="content_and_artifact")
async def confirm_respond_to_invite(config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, go ahead) to an invite answer you just drafted with
    draft_respond_to_invite. Actually sends the answer to the organizer.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _RSVP_KIND, _OTHER_RSVP_KINDS, "invite reply", "pending item", "confirm", check_expiry=True,
        )
        if isinstance(action, str):
            return action, None

        service, connection = await authed_service(user_id, "calendar", "v3")
        if service is None:
            return await not_connected_message(user_id, connection)

        payload = action.payload
        event = service.events().get(calendarId="primary", eventId=payload["event_id"]).execute()
        attendees = with_own_response(event.get("attendees") or [], payload["response"])
        if attendees is None:
            return "You're no longer on that invite, so there's nothing to answer.", None
        service.events().patch(
            calendarId="primary", eventId=payload["event_id"], body={"attendees": attendees}, sendUpdates="all",
        ).execute()

        action.status = PendingActionStatus.EXECUTED
        action.executed_result = {"event_id": payload["event_id"], "response": payload["response"]}
        await session.commit()
    done = {"accepted": "Accepted", "declined": "Declined", "tentative": "Replied maybe to"}[payload["response"]]
    return f"{done} \"{payload['summary']}\".", None


@tool
async def cancel_respond_to_invite(config: RunnableConfig) -> str:
    """Call this when the user declines or cancels a drafted invite answer
    (no, leave it, don't answer)."""
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _RSVP_KIND, _OTHER_RSVP_KINDS, "invite reply", "pending item", "cancel", check_expiry=False,
        )
        if isinstance(action, str):
            return action
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Okay - the invite was left unanswered."
