"""Calendar event normalization: produces the raw text Graphiti extracts from.

No entity/relation extraction happens here - see gmail.py's module docstring
for why (Graphiti's own LLM does that from the `content` this returns).
"""
from typing import Any, Dict
from datetime import datetime


class CalendarProcessor:
    """Normalizes a raw Calendar event into content ready for the graph."""

    async def process(self, raw_event: Dict[str, Any]) -> Dict[str, Any]:
        title = raw_event.get('title', 'Untitled')
        description = raw_event.get('description', '')
        start_time = raw_event.get('start_time')
        end_time = raw_event.get('end_time')
        location = raw_event.get('location', '')
        attendees = raw_event.get('attendees', [])
        organizer = raw_event.get('organizer_email', '')

        # "Name <email>" per attendee, not email alone - an email-only
        # list forces Graphiti's extraction to guess which later-mentioned
        # name (e.g. in the description) an email belongs to, and it was
        # found (2026-09, entity-resolution audit) to guess wrong: it
        # defaulted to attaching the ORGANIZER's email to an unrelated
        # attendee's Person node instead, fragmenting the user's own
        # identity across a dozen+ bogus nodes. Same fix shape as gmail.py's
        # "From: {sender}" header - state the binding explicitly in the
        # text instead of leaving it to be inferred across separate facts.
        attendee_labels = [
            f"{a['name']} <{a['email']}>" if a.get('name') else a['email']
            for a in attendees if a.get('email')
        ]
        attendee_emails = ", ".join(attendee_labels)
        content_lines = [
            f"Meeting: {title}",
            f"Organizer: {organizer}" if organizer else None,
            f"Attendees: {attendee_emails}" if attendee_emails else None,
            f"Location: {location}" if location else None,
            f"Start: {start_time}",
            f"End: {end_time}",
            "",
            description,
        ]
        content = "\n".join(line for line in content_lines if line is not None)

        return {
            'source_id': raw_event.get('id') or raw_event.get('google_event_id'),
            'content': content,
            'title': f"Calendar Event: {title}",
            'timestamp': datetime.utcnow().isoformat(),
            'metadata': {
                'connector_type': 'calendar',
                'event_id': raw_event.get('id'),
                'calendar_id': raw_event.get('calendar_id'),
                'google_event_id': raw_event.get('google_event_id'),
                'status': raw_event.get('status', 'CONFIRMED'),
                'start_time': start_time,
                'end_time': end_time,
                'is_recurring': bool(raw_event.get('recurrence')),
                'organizer': organizer,
                # Added 2026-10-31: calendar_events.timezone was the only
                # reader of this before that table was dropped (see
                # wi_nudges/repository.py's calendar_timezone) - wasn't
                # needed in metadata before since the column covered it.
                'timezone': raw_event.get('timezone'),
            },
        }
