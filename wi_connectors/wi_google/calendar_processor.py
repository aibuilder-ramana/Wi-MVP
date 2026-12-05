"""Calendar event normalization: a raw Google Calendar event becomes the
plain text + metadata every consumer reads, exactly like an email does.

No LLM call: an event is already structured (title, time, place, people),
so it is just written out as text. Nothing in the text changes when only
Google's own bookkeeping changes (etag, `updated`), so an event re-sent
with no real change has the same content hash and is not emitted again.
"""
import uuid
from typing import Any

from bs4 import BeautifulSoup

_PROCESSOR_VERSION = "calendar-processor-v1"
_MAX_DESCRIPTION_CHARS = 4000
_MAX_ATTENDEES = 50


def _when(event: dict[str, Any]) -> tuple[str, str | None, str | None, bool, str | None]:
    """(text, start, end, all_day, time_zone) for the event's time."""
    start, end = event.get("start") or {}, event.get("end") or {}
    if start.get("date"):
        # All-day: Google's end date is exclusive.
        text = f"All day, {start['date']}" + (f" to {end['date']} (end exclusive)" if end.get("date") and end["date"] != start["date"] else "")
        return text, start["date"], end.get("date"), True, start.get("timeZone")
    start_at, end_at = start.get("dateTime"), end.get("dateTime")
    tz = start.get("timeZone") or end.get("timeZone")
    text = f"{start_at} to {end_at}" + (f" ({tz})" if tz else "") if start_at else ""
    return text, start_at, end_at, False, tz


def _person(person: dict[str, Any]) -> str:
    email = person.get("email", "")
    name = person.get("displayName")
    return f"{name} <{email}>" if name and email else (name or email)


def _attendees(event: dict[str, Any]) -> list[dict[str, Any]]:
    return [a for a in event.get("attendees") or [] if not a.get("resource")][:_MAX_ATTENDEES]


def _description(event: dict[str, Any]) -> str:
    raw = event.get("description") or ""
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text("\n") if "<" in raw else raw
    text = "\n".join(line.rstrip() for line in text.splitlines()).strip()
    return text[:_MAX_DESCRIPTION_CHARS]


class CalendarProcessor:
    async def process(self, raw_item: dict[str, Any], *, user_id: uuid.UUID) -> dict[str, Any]:
        event = raw_item  # no LLM call here; user_id is part of the Processor contract
        event_id = event["id"]
        status = event.get("status", "confirmed")
        title = event.get("summary") or "(no title)"
        when_text, start, end, all_day, tz = _when(event)
        attendees = _attendees(event)
        organizer = event.get("organizer") or {}

        if status == "cancelled":
            # An incremental sync reports a deleted event with little more
            # than its id; whatever details are there are kept.
            lines = [f"Calendar event cancelled: {title}"]
            if when_text:
                lines.append(f"Was scheduled: {when_text}")
        else:
            lines = [f"Calendar event: {title}", f"Status: {status}"]
            if when_text:
                lines.append(f"When: {when_text}")
            if event.get("recurrence"):
                lines.append("Repeats: " + "; ".join(event["recurrence"]))
            if event.get("location"):
                lines.append(f"Where: {event['location']}")
            if event.get("hangoutLink"):
                lines.append(f"Video call: {event['hangoutLink']}")
            if organizer:
                lines.append(f"Organizer: {_person(organizer)}")
            if attendees:
                people = [
                    f"{_person(a)} ({a.get('responseStatus', 'needsAction')})" + (" [you]" if a.get("self") else "")
                    for a in attendees
                ]
                lines.append("Attendees: " + ", ".join(people))
            description = _description(event)
            if description:
                lines += ["", description]

        return {
            "source_id": event_id,
            "content": "\n".join(lines),
            "title": f"Event: {title}",
            "metadata": {
                "connector_type": "calendar",
                "event_id": event_id,
                "calendar_id": event.get("calendar_id", "primary"),
                "status": status,
                "event_type": event.get("eventType", "default"),
                "start": start,
                "end": end,
                "all_day": all_day,
                "time_zone": tz,
                "organizer": organizer.get("email"),
                "attendees": [a.get("email") for a in attendees if a.get("email")],
                "recurring_event_id": event.get("recurringEventId"),
                "updated": event.get("updated"),
                "html_link": event.get("htmlLink"),
                "processor_version": _PROCESSOR_VERSION,
            },
        }
