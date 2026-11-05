"""Calendar tool - live read, plus write actions (create event) gated
behind an explicit draft/confirm handshake. Fully independent from
email_tool.py - see that module's docstring for why these are two
separate tools rather than one combined module.
"""
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from wi_data_access.models import PendingActionStatus
from wi_data_access.utils.database import db_manager

from ..config import get_settings
from ..helpers._google_connection import authed_service, not_connected_message
from ..helpers._pending_actions import create_pending_action, resolve_pending

_KIND = "create_event"
_OTHER_KINDS = ["send_email"]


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
