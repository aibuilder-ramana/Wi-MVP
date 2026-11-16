"""Calendar tool - live read, plus write actions (create event) gated
behind an explicit draft/confirm handshake. Fully independent from
email_tool.py - see that module's docstring for why these are two
separate tools rather than one combined module.
"""
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from wi_common.db.models import PendingActionStatus
from wi_common.db.session import db_manager

from ..config import get_settings
from ..helpers._google_connection import authed_service, not_connected_message
from ..helpers._pending_actions import create_pending_action, other_write_kinds, resolve_pending

_KIND = "create_event"
_OTHER_KINDS = other_write_kinds(_KIND)
_UPDATE_KIND = "update_event"
_OTHER_UPDATE_KINDS = other_write_kinds(_UPDATE_KIND)
_DELETE_KIND = "delete_event"
_OTHER_DELETE_KINDS = other_write_kinds(_DELETE_KIND)


@tool(response_format="content_and_artifact")
async def get_upcoming_events(config: RunnableConfig, max_results: int = 10) -> Tuple[str, Optional[dict]]:
    """Get the user's upcoming calendar events directly from Google
    Calendar, live - use for "what's on my calendar" style questions about
    the near future.
    """
    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "calendar", "v3")
    if service is None:
        return await not_connected_message(user_id, connection)
    now = datetime.now(timezone.utc).isoformat()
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
async def draft_create_event(
    summary: str,
    start_iso: str,
    end_iso: str,
    config: RunnableConfig,
    attendees: Optional[List[str]] = None,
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
async def confirm_create_event(config: RunnableConfig) -> Tuple[str, Optional[dict]]:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, create it, go ahead) to an event you just drafted with
    draft_create_event. Actually creates the real calendar event.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action, error = await resolve_pending(
            session, user_id, _KIND, _OTHER_KINDS, "calendar event", "email", "confirm", check_expiry=True,
        )
        if error:
            return error, None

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
        action, error = await resolve_pending(
            session, user_id, _KIND, _OTHER_KINDS, "calendar event", "email", "cancel", check_expiry=False,
        )
        if error:
            return error
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the event was not created."


async def _find_single_event(service, query: str) -> Tuple[Optional[dict], int]:
    """Looks up upcoming events matching free text (summary, location,
    attendees - whatever Calendar's own `q` search matches), the same
    live lookup get_upcoming_events does, restricted to one event.
    Returns (event, 1) on an unambiguous match, or (None, count) for the
    caller to report when it's zero or more than one.
    """
    now = datetime.now(timezone.utc).isoformat()
    results = service.events().list(
        calendarId="primary", q=query, timeMin=now, maxResults=5,
        singleEvents=True, orderBy="startTime",
    ).execute()
    items = results.get("items", [])
    return (items[0], 1) if len(items) == 1 else (None, len(items))


def _event_start(event: dict) -> str:
    return event.get("start", {}).get("dateTime", event.get("start", {}).get("date", "?"))


def _event_end(event: dict) -> str:
    return event.get("end", {}).get("dateTime", event.get("end", {}).get("date", "?"))


@tool(response_format="content_and_artifact")
async def draft_update_event(
    event_query: str,
    config: RunnableConfig,
    new_summary: Optional[str] = None,
    new_start_iso: Optional[str] = None,
    new_end_iso: Optional[str] = None,
    new_location: Optional[str] = None,
) -> Tuple[str, Optional[dict]]:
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
    Only call confirm_update_event after the user has explicitly
    confirmed in their very next message.
    """
    user_id = config["configurable"]["user_id"]
    for value, label in ((new_start_iso, "new_start_iso"), (new_end_iso, "new_end_iso")):
        if value is None:
            continue
        try:
            has_offset = datetime.fromisoformat(value).tzinfo is not None
        except ValueError:
            return f"{label} must be a valid ISO 8601 datetime.", None
        if not has_offset:
            return f"{label} must include a UTC offset (e.g. -07:00 or Z) - retry with one, don't ask the user.", None

    service, connection = await authed_service(user_id, "calendar", "v3")
    if service is None:
        return await not_connected_message(user_id, connection)
    event, count = await _find_single_event(service, event_query)
    if count == 0:
        return f"Couldn't find an upcoming event matching \"{event_query}\". Try get_upcoming_events to see what's there.", None
    if count > 1:
        return f"More than one upcoming event matches \"{event_query}\" - ask the user which one they mean.", None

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
    change_lines = []
    if new_summary:
        change_lines.append(f"title to \"{new_summary}\"")
    if new_start_iso:
        change_lines.append(f"start to {new_start_iso}")
    if new_end_iso:
        change_lines.append(f"end to {new_end_iso}")
    if new_location:
        change_lines.append(f"location to \"{new_location}\"")
    changes_text = ", ".join(change_lines) if change_lines else "no changes given - ask the user what to change"
    return (
        f"Found \"{event.get('summary', '(no title)')}\" at {_event_start(event)}. "
        f"Change {changes_text}.\nReply 'yes' to update it, or tell me what to change."
    ), None


@tool(response_format="content_and_artifact")
async def confirm_update_event(config: RunnableConfig) -> Tuple[str, Optional[dict]]:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, update it, go ahead) to a change you just drafted with
    draft_update_event. Actually applies the change to the real calendar
    event.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action, error = await resolve_pending(
            session, user_id, _UPDATE_KIND, _OTHER_UPDATE_KINDS, "calendar event change", "pending item", "confirm", check_expiry=True,
        )
        if error:
            return error, None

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
        action, error = await resolve_pending(
            session, user_id, _UPDATE_KIND, _OTHER_UPDATE_KINDS, "calendar event change", "pending item", "cancel", check_expiry=False,
        )
        if error:
            return error
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the event was not changed."


@tool(response_format="content_and_artifact")
async def draft_delete_event(event_query: str, config: RunnableConfig) -> Tuple[str, Optional[dict]]:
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
    event, count = await _find_single_event(service, event_query)
    if count == 0:
        return f"Couldn't find an upcoming event matching \"{event_query}\". Try get_upcoming_events to see what's there.", None
    if count > 1:
        return f"More than one upcoming event matches \"{event_query}\" - ask the user which one they mean.", None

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
async def confirm_delete_event(config: RunnableConfig) -> Tuple[str, Optional[dict]]:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, delete it, go ahead) to a deletion you just drafted with
    draft_delete_event. Actually deletes the real calendar event.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action, error = await resolve_pending(
            session, user_id, _DELETE_KIND, _OTHER_DELETE_KINDS, "calendar event deletion", "pending item", "confirm", check_expiry=True,
        )
        if error:
            return error, None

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
        action, error = await resolve_pending(
            session, user_id, _DELETE_KIND, _OTHER_DELETE_KINDS, "calendar event deletion", "pending item", "cancel", check_expiry=False,
        )
        if error:
            return error
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the event was not deleted."
