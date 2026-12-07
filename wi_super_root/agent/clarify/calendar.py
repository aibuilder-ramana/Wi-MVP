"""Clarify for a calendar event (draft_create_event): Wi can't book one
without what it is and when. Everything else is Wi's to choose - the title,
a 30-minute length - and shows in the draft the user says yes to.

finish(): the user answered the question - their answer is filled in (one
narrow call; the time read in their own time zone, checked in code: a real
time, not in the past, words they actually wrote), and the draft is shown,
or what is still missing asked once more. A time code can't read goes to
the agent.
"""
import uuid
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.runnables import RunnableConfig

from wi_super_root.agent import untrusted
from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.clarify.missing_details import Detail, Settled, Waiting
from wi_super_root.agent.memory.user_attributes import resolve_timezone

TOOL = "draft_create_event"
DEFAULT_MINUTES = 30
REQUIRED = (
    Detail("summary", "What's it for - a call, a meeting, something else?", ("A call", "A meeting")),
    Detail("start_iso", "When should it be - which day and time?"),
)
FIELDS = ("summary", "when_said", "start_local", "attendees", "location")
# A time a few minutes ago is still "now", not the past.
PAST_GRACE = timedelta(minutes=5)

_SYSTEM = """Wi, a WhatsApp assistant, asked the user for what it needs to put an event on their calendar. From what they asked for and their answer, fill:
- "summary": what it is, as a short title ("Call with Ravi", "Dentist"), else what is already known, else "".
- "when_said": the user's own words for when, copied exactly from what they asked for or their answer ("tomorrow at 3pm"), else "".
- "start_local": that time as YYYY-MM-DDTHH:MM in the user's time zone, worked out from the current time given; "" if when_said is "" or doesn't give both a day and a time.
- "attendees": email addresses of people to invite that they gave, comma-separated, else "".
- "location": a place they gave, else "".
Never add anything the user didn't give."""


def action(summary: str) -> str:
    return f"the calendar event{' ' + repr(summary) if summary else ''}"


def start_time(local: str, zone: ZoneInfo, now: datetime) -> datetime | None:
    """The model's local time, in the user's zone - None when it isn't a
    real time or it is already past."""
    try:
        start = datetime.fromisoformat(local)
    except ValueError:
        return None
    start = start.replace(tzinfo=zone) if start.tzinfo is None else start
    return start if start >= now - PAST_GRACE else None


def time_note(tz_name: str, now: datetime) -> str:
    return f"Current time in the user's time zone ({tz_name}): {now:%A %d %B %Y, %H:%M}\n"


def settle(waiting: Waiting, filled: dict[str, str], zone: ZoneInfo, now: datetime) -> Settled:
    """The answer's fields, checked: the time must be the user's own words,
    a real time and not past (else the agent asks about it); a second miss
    goes to the agent."""
    summary = filled["summary"] or waiting.known.get("summary", "")
    # The time must come from the user: words they actually wrote.
    said = missing_details.quoted_in(filled["when_said"], waiting.users_words)
    start = start_time(filled["start_local"], zone, now) if said and filled["start_local"] else None
    attendees = [a.strip() for a in (filled["attendees"] or waiting.known.get("attendees", "")).split(",") if a.strip()]
    location = filled["location"] or waiting.known.get("location", "")
    fields: dict[str, Any] = {"summary": summary, "start": start, "attendees": attendees, "location": location}
    if said and filled["start_local"] and start is None:
        return Settled("agent", fields)          # a time code can't read, or in the past: the agent asks about it
    needed = missing_details.missing(REQUIRED, {"summary": summary, "start_iso": start.isoformat() if start else ""})
    if needed:
        if waiting.again:
            return Settled("agent", fields)
        known = {"summary": summary, "when": filled["when_said"] if said else waiting.known.get("when", ""),
                 "attendees": ", ".join(attendees), "location": location}
        return Settled("ask", fields, tuple(needed), known)
    return Settled("draft", fields)


async def finish(user_id: uuid.UUID, waiting: Waiting, config: RunnableConfig) -> tuple[str, dict[str, Any] | None] | None:
    """The draft, or the question for what is still missing; None: the
    agent carries the request on."""
    tz_name, _ = await resolve_timezone(user_id, config["configurable"].get("from_number"))
    try:
        zone = ZoneInfo(tz_name or "")
    except (ZoneInfoNotFoundError, ValueError):
        return None
    now = datetime.now(zone)
    filled = await missing_details.fill(user_id, _SYSTEM, waiting.prompt(time_note(str(tz_name), now)), FIELDS)
    if filled is None:
        return None
    settled = settle(waiting, filled, zone, now)
    f = settled.fields
    if settled.outcome == "ask":
        await missing_details.done(user_id, TOOL)
        return await missing_details.ask(user_id, TOOL, action(f["summary"]), settled.needed, {}, settled.known,
                                         request=waiting.request, again=True)
    if settled.outcome != "draft" or f["start"] is None:
        return None
    from wi_super_root.agent.tools.google.calendar_tool import make_draft  # noqa: PLC0415 - the tool imports this module
    unchecked = [a for a in untrusted.addresses_in(f["attendees"]) if not missing_details.quoted_in(a, waiting.users_words)]
    return await make_draft(user_id, f["summary"], f["start"].isoformat(), "", f["attendees"], f["location"], unchecked)
