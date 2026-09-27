"""Exact, code-computed "what do I have going on about topic X - emails
or meetings" - combines people.py's email-sender lookup with events.py's
calendar-event lookup into one result covering BOTH sources. The first
version of this domain (2026-09) only ever computed the email side
(reusing people.py directly, source="email") - it never included the
calendar half at all, so an answer like "9 items: [9 email senders]"
looked complete but silently omitted every calendar event, confirmed via
the full golden-suite run (cross_type_gardening: 9 correct senders,
0 events, when 3 real "Gardening review" meetings existed).
"""
import uuid
from typing import Dict, List

from ._shared import CategoryArg
from .events import compute_events_result
from .people import compute_people_result


async def compute_cross_type_result(
    user_id: uuid.UUID, keywords: List[str], category: CategoryArg,
) -> Dict:
    people_result = await compute_people_result(
        user_id, keywords, intersection=False, source="email", category=category,
    )
    events_result = await compute_events_result(user_id, keywords, category)
    return {
        "email_senders": people_result["names"],
        "email_sender_count": people_result["count"],
        "event_titles": events_result["titles"],
        "event_count": events_result["count"],
    }
