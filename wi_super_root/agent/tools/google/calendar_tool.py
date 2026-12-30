"""Calendar tool - live read, plus write actions (create event) gated
behind an explicit draft/confirm handshake. Fully independent from
email_tool.py - see that module's docstring for why these are two
separate tools rather than one combined module.
"""
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_super_root import telemetry
from wi_super_root.agent import untrusted
from wi_super_root.agent.clarify import calendar as calendar_clarify
from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.connections.google import (
    authed_service,
    authed_services,
    binding,
    draft_connection,
    missing_write_permission,
    not_connected_message,
)
from wi_super_root.agent.memory.user_attributes import stored_timezone
from wi_super_root.agent.tools.google.requests import execute, explain_errors, submit
from wi_super_root.agent.waiting import drafts, open_items
from wi_super_root.agent.waiting.store import UNDO_EVENT_KIND, claim, create_pending_action, ref
from wi_super_root.config import get_settings

# Past meetings are found this far back (find_events, same_people_as):
# "resend last week's invite" must see last week (W-001).
PAST_DAYS = 30
AHEAD_DAYS = 60
MAX_GUESTS_SHOWN = 8

_KIND = "create_event"
_UPDATE_KIND = "update_event"
_DELETE_KIND = "delete_event"
_RSVP_KIND = "respond_event"


def _parsed(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def when_text(start: str, end: str = "") -> str:
    """"Thu 10 Dec, 8:30-9:00 AM" from ISO strings, in their own offset -
    what the user reads, never the raw ISO (W-005). A date alone: "Thu 10
    Dec (all day)". Unreadable: as given."""
    s = _parsed(start)
    if s is None:
        return start or "?"
    day = f"{s:%a} {s.day} {s:%b}"
    if len(start.strip()) == 10:
        return f"{day} (all day)"

    def clock(d: datetime) -> str:
        return f"{d.hour % 12 or 12}:{d.minute:02d}"

    def half(d: datetime) -> str:
        return "AM" if d.hour < 12 else "PM"

    e = _parsed(end) if end else None
    if e is None:
        return f"{day}, {clock(s)} {half(s)}"
    if e.date() != s.date():
        return f"{day}, {clock(s)} {half(s)} to {e:%a} {e.day} {e:%b}, {clock(e)} {half(e)}"
    if half(s) == half(e):
        return f"{day}, {clock(s)}-{clock(e)} {half(e)}"
    return f"{day}, {clock(s)} {half(s)}-{clock(e)} {half(e)}"


def guests(event: dict[str, Any]) -> list[str]:
    """The people invited to an event, by email - not the user, not rooms."""
    return [a["email"] for a in event.get("attendees") or []
            if a.get("email") and not a.get("self") and not a.get("resource")]


# The user's own answer to an invite someone else sent (attendees[self].responseStatus).
_OWN_REPLY = {"needsAction": "you haven't replied yet", "declined": "you declined",
              "tentative": "you said maybe", "accepted": "you accepted"}


def own_reply(event: dict[str, Any]) -> str:
    """"from X - you haven't replied yet" for an invite from someone else; ""
    for the user's own events."""
    organizer = event.get("organizer") or {}
    me = next((a for a in event.get("attendees") or [] if a.get("self")), None)
    if organizer.get("self") or me is None:
        return ""
    status = _OWN_REPLY.get(str(me.get("responseStatus") or ""), "")
    sender = organizer.get("displayName") or organizer.get("email") or ""
    parts = [f"invite from {sender}" if sender else "an invite", status]
    return " (" + " - ".join(p for p in parts if p) + ")"


def event_line(event: dict[str, Any], now: datetime | None = None) -> str:
    """One event for the agent: title, readable time, (past), who's invited,
    and for an invite from someone else, whether the user has answered it."""
    start, end = _event_start(event), _event_end(event)
    begun = _parsed(start)
    past = " (past)" if now and begun and begun.tzinfo and begun < now else ""
    people = guests(event)
    shown = ", ".join(people[:MAX_GUESTS_SHOWN]) + (f" and {len(people) - MAX_GUESTS_SHOWN} more" if len(people) > MAX_GUESTS_SHOWN else "")
    return (f"- {event.get('summary', '(no title)')}, {when_text(start, end)}{past}" + (f", with {shown}" if people else "")
            + own_reply(event))


def _labelled(line: str, connection: Any, services: Sequence[tuple[Any, Any]]) -> str:
    return f"{line}, in {connection.google_email}" if len(services) > 1 else line


def _start_key(event: dict[str, Any]) -> str:
    begun = _parsed(_event_start(event))
    return begun.astimezone(UTC).isoformat() if begun and begun.tzinfo else _event_start(event)


@tool(response_format="content_and_artifact")
@explain_errors
async def get_upcoming_events(config: RunnableConfig, max_results: int = 10) -> tuple[str, dict[str, Any] | None]:
    """Get the user's upcoming calendar events directly from Google
    Calendar, live - use for "what's on my calendar" style questions about
    the near future.
    """
    user_id = config["configurable"]["user_id"]
    services, broken = await authed_services(user_id, "calendar", "v3")
    if not services:
        return await not_connected_message(user_id, broken)
    now = datetime.now(UTC).isoformat()
    found: list[tuple[dict[str, Any], Any]] = []
    for service, connection in services:
        results = await execute(service.events().list(
            calendarId="primary", timeMin=now, maxResults=max_results,
            singleEvents=True, orderBy="startTime",
        ))
        found.extend((event, connection) for event in results.get("items", []))
    found.sort(key=lambda pair: _start_key(pair[0]))
    lines = [_labelled(event_line(event), connection, services) for event, connection in found[:max_results]]
    return (untrusted.wrap("calendar events", "\n".join(lines)) if lines else "No upcoming events found."), None


@tool(response_format="content_and_artifact")
@explain_errors
async def find_events(config: RunnableConfig, query: str = "", days_back: int = PAST_DAYS,
                      days_ahead: int = AHEAD_DAYS) -> tuple[str, dict[str, Any] | None]:
    """Find meetings on the user's calendar by title words, a person's name
    or email, or a place - PAST ones included (up to days_back, default 30)
    as well as upcoming ones: "what was my last meeting with Rahul", "who
    was in yesterday's design review", "when did I meet the skin care
    specialist". Each comes with its time, (past) when it's over, and who
    was invited. Leave query empty to list everything in that window. For
    meeting invitations sitting in their Gmail ("check the meetings from
    Gmail"), also use search_emails ("invitation" plus the name)."""
    user_id = config["configurable"]["user_id"]
    services, broken = await authed_services(user_id, "calendar", "v3")
    if not services:
        return await not_connected_message(user_id, broken)
    now = datetime.now(UTC)
    days_back, days_ahead = max(0, min(days_back, 365)), max(0, min(days_ahead, 365))
    params: dict[str, Any] = {"calendarId": "primary", "timeMin": (now - timedelta(days=days_back)).isoformat(),
                              "timeMax": (now + timedelta(days=days_ahead)).isoformat(), "maxResults": 25,
                              "singleEvents": True, "orderBy": "startTime"}
    if query.strip():
        params["q"] = query.strip()
    found = [(e, c) for service, c in services for e in (await execute(service.events().list(**params))).get("items", [])]
    if not found:
        where = f" matching \"{query.strip()}\"" if query.strip() else ""
        return f"No events{where} in the last {days_back} days or the next {days_ahead}.", None
    found.sort(key=lambda pair: _start_key(pair[0]))
    return untrusted.wrap("calendar events", "\n".join(_labelled(event_line(e, now), c, services) for e, c in found)), None


async def _people_of(services: Sequence[tuple[Any, Any]], query: str) -> list[str] | str:
    """The people invited to the meeting `query` names - past (PAST_DAYS)
    or upcoming - to invite again (W-002). The message to give instead when
    it isn't found, had no one else, or several meetings with different
    people match."""
    now = datetime.now(UTC)
    items: list[dict[str, Any]] = [e for service, _ in services for e in (await execute(service.events().list(
        calendarId="primary", q=query, timeMin=(now - timedelta(days=PAST_DAYS)).isoformat(),
        timeMax=(now + timedelta(days=AHEAD_DAYS)).isoformat(), maxResults=10, singleEvents=True, orderBy="startTime",
    ))).get("items", [])]
    if not items:
        return (f"Couldn't find a meeting matching \"{query}\" in the last {PAST_DAYS} days or upcoming - "
                "ask the user which meeting, or who to invite.")
    lists = {tuple(sorted(p.lower() for p in guests(e))) for e in items}
    lists.discard(())
    if not lists:
        return f"\"{items[-1].get('summary', query)}\" had no one else invited - ask the user who to invite."
    if len(lists) > 1:
        options = "\n".join(event_line(e, now) for e in items if guests(e))
        return f"More than one meeting matching \"{query}\" has different people - ask the user which one:\n{options}"
    return guests(next(e for e in items if guests(e)))


@tool(response_format="content_and_artifact")
@explain_errors
async def draft_create_event(  # noqa: PLR0913 - LangChain @tool: the parameters are the tool schema the model fills
    config: RunnableConfig,
    state: Annotated[dict[str, Any], InjectedState],
    summary: str = "",
    start_iso: str = "",
    end_iso: str = "",
    attendees: list[str] | None = None,
    location: str = "",
    when_said: str = "",
    same_people_as: str = "",
    from_account: str = "",
) -> tuple[str, dict[str, Any] | None]:
    """Draft a calendar event. This does NOT create it - it only prepares
    a draft and asks the user to confirm. start_iso/end_iso must be ISO
    8601 datetimes INCLUDING a UTC offset (e.g. "2026-10-20T15:00:00-07:00"
    or "...Z") - a naive datetime with no offset is rejected (see below),
    since Google Calendar's API itself rejects it later with a much less
    actionable error. With no one invited it is added at once with [Undo];
    with attendees it is shown with Yes / No. Either way the user's answer
    is carried out without you.
    Fill in only what the user said: leave `summary` or `start_iso` empty if
    they haven't said what it is or when - never invent them; the tool asks
    them itself and keeps the request waiting. No end time given: 30 minutes.
    when_said: the user's own words for when, copied exactly from their
    message ("tomorrow at 3pm"); start_iso is your reading of them. Without
    them the tool asks - and its question is then your whole reply: stop.
    same_people_as: to invite the people of another meeting, past or
    upcoming ("send this invite again to the same people", "same people as
    last Friday's review") - free text naming that meeting; the tool finds
    it and invites its people (shown with Yes / No, and they get an email
    invite). To add people to a meeting already on the calendar, use
    draft_update_event with add_attendees instead - never a new event.
    from_account: an explicit address must match the connected Google account.
    """
    user_id = config["configurable"]["user_id"]
    copied: list[str] = []
    if same_people_as.strip():
        services, broken = await authed_services(user_id, "calendar", "v3")
        if not services:
            return await not_connected_message(user_id, broken)
        found = await _people_of(services, same_people_as.strip())
        if isinstance(found, str):
            return found, None
        copied = found
    # What they already gave while this event waited for details.
    remembered = await missing_details.recall(user_id, calendar_clarify.TOOL)
    summary, location = summary or remembered.get("summary", ""), location or remembered.get("location", "")
    if not attendees and remembered.get("attendees"):
        attendees = [a.strip() for a in remembered["attendees"].split(",") if a.strip()]
    attendees = _merged(attendees or [], copied)
    # The time must come from the user: words they actually wrote.
    start = start_iso if missing_details.said_by_user(when_said, state) else ""
    needed = missing_details.missing(calendar_clarify.REQUIRED, {"summary": summary, "start_iso": start})
    if needed:
        return await missing_details.ask(user_id, calendar_clarify.TOOL, calendar_clarify.action(summary), needed, state,
                                         known={"summary": summary, "when": when_said,
                                                "attendees": ", ".join(attendees or []), "location": location})
    # People copied from the meeting the user named are theirs to invite; any
    # other address not in their own words gets the check note.
    unchecked = [a for a in untrusted.addresses_in(attendees or [])
                 if a not in copied and not missing_details.said_by_user(a, state)]
    return await make_draft(user_id, summary, start_iso, end_iso, attendees or [], location, unchecked, from_account)


def _merged(first: Sequence[str], more: Sequence[str]) -> list[str]:
    """Both lists, in order, each address once (case-insensitive)."""
    seen: set[str] = set()
    out: list[str] = []
    for address in [*first, *more]:
        if address.strip() and address.strip().lower() not in seen:
            seen.add(address.strip().lower())
            out.append(address.strip())
    return out


async def make_draft(  # noqa: PLR0913 - the event's fields
    user_id: uuid.UUID, summary: str, start_iso: str, end_iso: str, attendees: list[str], location: str,
    unchecked: Sequence[str] = (), from_account: str = "",
) -> tuple[str, dict[str, Any] | None]:
    """The event draft, shown with Yes / No - from the tool, or from code
    when the user's answer completed it (agent/clarify/calendar.py). No end:
    30 minutes."""
    if not end_iso.strip():
        try:
            end_iso = (datetime.fromisoformat(start_iso) + timedelta(minutes=calendar_clarify.DEFAULT_MINUTES)).isoformat()
        except ValueError:
            return "start_iso must be a valid ISO 8601 datetime.", None
    try:
        start_has_offset = datetime.fromisoformat(start_iso).tzinfo is not None
        end_has_offset = datetime.fromisoformat(end_iso).tzinfo is not None
    except ValueError:
        return "start_iso/end_iso must be valid ISO 8601 datetimes.", None
    if not (start_has_offset and end_has_offset):
        return "start_iso/end_iso must include a UTC offset (e.g. -07:00 or Z) - retry with one, don't ask the user.", None

    # Without Google there is no draft: the Connect Google prompt instead.
    target = await draft_connection(user_id, "calendar", from_account)
    if isinstance(target, tuple):
        return target
    account = target.google_email if from_account else ""
    ttl = get_settings().agent.pending_action_ttl_minutes
    await missing_details.done(user_id, calendar_clarify.TOOL)
    item = await create_pending_action(user_id, _KIND, {
        "summary": summary, "start_iso": start_iso, "end_iso": end_iso,
        "attendees": attendees, "location": location, **binding(target),
    }, ttl)
    if not attendees and get_settings().agent.calendar_holds_at_once:
        return await _add_at_once(user_id, item, ttl)
    attendee_note = f", inviting {', '.join(attendees)} (they get an email invite)" if attendees else ""
    on = f" on {account}'s calendar" if account else ""
    return drafts.shown(
        f"Draft ready - {summary}, {when_text(start_iso, end_iso)}{on}{attendee_note}.\n"
        + (f"{untrusted.check_note(unchecked)}\n" if unchecked else "")
        + f"Create it? Or tell me what to change.", item)


async def _add_at_once(user_id: uuid.UUID, item: PendingAgentAction, ttl: int) -> tuple[str, dict[str, Any] | None]:
    """A hold on the user's own calendar (no one invited): added now, with
    [Undo] for ttl minutes - confirmation weighed by risk (an invite goes to
    other people and still needs the yes). Not connected: the message."""
    async with db_manager.session() as session:
        claimed = await claim(session, item)
        if claimed is None:
            return "That event is already being added.", None
        text, artifact = await create_event(claimed, session, user_id)
        event_id = (claimed.executed_result or {}).get("event_id") if claimed.status == PendingActionStatus.EXECUTED else None
    if not event_id:
        return text, artifact
    p = item.payload
    undo = await create_pending_action(user_id, UNDO_EVENT_KIND, {
        "event_id": event_id, "summary": p["summary"], "start_iso": p["start_iso"], "end_iso": p["end_iso"],
        "google_connection_id": p["google_connection_id"]}, ttl)
    telemetry.draft_outcome.add(1, {"kind": _KIND, "outcome": "at_once"})
    added = f"Added to your calendar: {p['summary']}, {when_text(p['start_iso'], p['end_iso'])}."
    return added, {"kind": "draft", "text": added, "buttons": [open_items.button(ref(undo), "u", "Undo")]}


@explain_errors
async def remove_added_event(action: PendingAgentAction, session: AsyncSession, user_id: uuid.UUID) -> tuple[str, dict[str, Any] | None]:
    """[Undo] on an event added at once: it is deleted from the calendar."""
    service, connection = await authed_service(user_id, "calendar", "v3", draft=action.payload)
    if service is None:
        return await not_connected_message(user_id, connection)
    await submit(service.events().delete(calendarId="primary", eventId=action.payload["event_id"]), action, session)
    action.status = PendingActionStatus.EXECUTED
    action.executed_result = {"removed": True}
    await session.commit()
    return f"Removed \"{action.payload['summary']}\" from your calendar.", None


@explain_errors
async def create_event(action: PendingAgentAction, session: AsyncSession, user_id: uuid.UUID) -> tuple[str, dict[str, Any] | None]:
    """The confirmed event draft (waiting/drafts.py): creates the real event."""
    service, connection = await authed_service(user_id, "calendar", "v3", draft=action.payload)
    if service is None:
        return await not_connected_message(user_id, connection)

    payload = action.payload
    event = {
        "summary": payload["summary"],
        "start": {"dateTime": payload["start_iso"]},
        "end": {"dateTime": payload["end_iso"]},
        "location": payload.get("location", ""),
    }
    invites: dict[str, Any] = {}
    if payload.get("attendees"):
        event["attendees"] = [{"email": a} for a in payload["attendees"]]
        invites = {"sendUpdates": "all"}       # Google emails them the invite (W-004)
    created = await submit(service.events().insert(calendarId="primary", body=event, **invites), action, session)

    action.status = PendingActionStatus.EXECUTED
    action.executed_result = {"event_id": created.get("id")}
    await session.commit()
    who = f" and sent the invite to {', '.join(payload['attendees'])}" if payload.get("attendees") else ""
    return f"Created the event: {payload['summary']}{who}.", None


async def _find_single_event(services: Sequence[tuple[Any, Any]], query: str) -> tuple[dict[str, Any], Any] | str:
    """Looks up upcoming events matching free text (summary, location,
    attendees - whatever Calendar's own `q` search matches), the same
    live lookup get_upcoming_events does, restricted to one event.
    Use the connected Google account. Returns (the event, its account's
    connection) on an unambiguous match, or the message to send instead
    when there is none or more than one.
    """
    now = datetime.now(UTC).isoformat()
    items = [(e, c) for service, c in services for e in (await execute(service.events().list(
        calendarId="primary", q=query, timeMin=now, maxResults=5,
        singleEvents=True, orderBy="startTime",
    ))).get("items", [])]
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


@dataclass(frozen=True)
class _People:
    attendees: list[dict[str, Any]]      # the event's whole guest list after the change
    added: list[str]
    removed: list[str]

    @property
    def changed(self) -> bool:
        return bool(self.added or self.removed)


def _people_change(event: dict[str, Any], add: Sequence[str], remove: Sequence[str]) -> _People:
    """The event's attendees with `add` invited and `remove` taken off -
    existing guests keep their replies (W-003)."""
    current: list[dict[str, Any]] = list(event.get("attendees") or [])
    have = {str(a.get("email", "")).lower() for a in current}
    gone = {r.strip().lower() for r in remove if r.strip()}
    removed = [str(a["email"]) for a in current if str(a.get("email", "")).lower() in gone]
    kept = [a for a in current if str(a.get("email", "")).lower() not in gone]
    added = [a for a in _merged([], add) if a.lower() not in have]
    return _People([*kept, *({"email": a} for a in added)], added, removed)


def _changes_text(new_summary: str | None, new_start_iso: str | None, new_end_iso: str | None, new_location: str | None,
                  people: _People | None = None) -> str:
    change_lines = []
    if new_summary:
        change_lines.append(f"title to \"{new_summary}\"")
    if new_start_iso:
        change_lines.append(f"start to {when_text(new_start_iso)}")
    if new_end_iso:
        change_lines.append(f"end to {when_text(new_end_iso)}")
    if new_location:
        change_lines.append(f"location to \"{new_location}\"")
    if people and people.added:
        change_lines.append(f"invite {', '.join(people.added)} (they get an email invite)")
    if people and people.removed:
        change_lines.append(f"take off {', '.join(people.removed)}")
    return ", ".join(change_lines) if change_lines else "no changes given - ask the user what to change"


@tool(response_format="content_and_artifact")
@explain_errors
async def draft_update_event(  # noqa: PLR0913 - LangChain @tool: the parameters are the tool schema the model fills
    event_query: str,
    config: RunnableConfig,
    new_summary: str | None = None,
    new_start_iso: str | None = None,
    new_end_iso: str | None = None,
    new_location: str | None = None,
    new_start_time: str | None = None,
    add_attendees: list[str] | None = None,
    remove_attendees: list[str] | None = None,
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
    add_attendees / remove_attendees: email addresses to invite to, or take
    off, the meeting ("add priya@x.com to tomorrow's standup", "did you add
    the others?" - invite them here, never by drafting a new event). Those
    added get an email invite.
    It is shown with Yes / No; the user's answer is carried out without you.
    """
    user_id = config["configurable"]["user_id"]
    offset_error = _offset_error(new_start_iso, new_end_iso)
    if offset_error:
        return offset_error, None

    services, broken = await authed_services(user_id, "calendar", "v3")
    if not services:
        return await not_connected_message(user_id, broken)
    found = await _find_single_event(services, event_query)
    if isinstance(found, str):
        return found, None
    event, connection = found
    if missing := missing_write_permission(connection, "calendar"):
        return await not_connected_message(user_id, missing)

    if new_start_time and not new_start_iso:
        moved = same_day_at(event, new_start_time)
        if moved is None:
            return "new_start_time must be HH:MM (24h), and only works for an event with a set time - retry, don't ask the user.", None
        new_start_iso, moved_end = moved
        new_end_iso = new_end_iso or moved_end

    people = _people_change(event, add_attendees or [], remove_attendees or [])
    ttl = get_settings().agent.pending_action_ttl_minutes
    item = await create_pending_action(user_id, _UPDATE_KIND, {
        "event_id": event["id"],
        "summary": new_summary or event.get("summary", "(no title)"),
        "start_iso": new_start_iso or _event_start(event),
        "end_iso": new_end_iso or _event_end(event),
        "changes": {
            "summary": new_summary, "start_iso": new_start_iso,
            "end_iso": new_end_iso, "location": new_location,
            **({"attendees": people.attendees} if people.changed else {}),
        },
        **binding(connection),
    }, ttl)
    changes_text = _changes_text(new_summary, new_start_iso, new_end_iso, new_location, people)
    return drafts.shown(
        f"Found \"{event.get('summary', '(no title)')}\", {when_text(_event_start(event), _event_end(event))}. "
        f"Change {changes_text}.\nUpdate it? Or tell me what to change.", item)


@explain_errors
async def update_event(action: PendingAgentAction, session: AsyncSession, user_id: uuid.UUID) -> tuple[str, dict[str, Any] | None]:
    """The confirmed change (waiting/drafts.py): applies it to the real event."""
    service, connection = await authed_service(user_id, "calendar", "v3", draft=action.payload)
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
    if changes.get("attendees") is not None:
        body["attendees"] = changes["attendees"]
    # Everyone invited hears about the change; a new guest gets the invite.
    updated = await submit(service.events().patch(
        calendarId="primary", eventId=action.payload["event_id"], body=body, sendUpdates="all",
    ), action, session)

    action.status = PendingActionStatus.EXECUTED
    action.executed_result = {"event_id": updated.get("id")}
    await session.commit()
    return f"Updated the event: {updated.get('summary', action.payload['summary'])}.", None


@tool(response_format="content_and_artifact")
@explain_errors
async def draft_delete_event(event_query: str, config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Draft the deletion of an EXISTING calendar event already on the
    user's calendar. This does NOT delete it yet - it looks the event up
    and asks the user to confirm. event_query is free text identifying
    the event - title words, attendee, location, whatever the user said
    - NOT an event ID; it's looked up live among upcoming events only.
    It is shown with Yes / No; the user's answer is carried out without you.
    """
    user_id = config["configurable"]["user_id"]
    services, broken = await authed_services(user_id, "calendar", "v3")
    if not services:
        return await not_connected_message(user_id, broken)
    found = await _find_single_event(services, event_query)
    if isinstance(found, str):
        return found, None
    event, connection = found
    if missing := missing_write_permission(connection, "calendar"):
        return await not_connected_message(user_id, missing)

    ttl = get_settings().agent.pending_action_ttl_minutes
    item = await create_pending_action(user_id, _DELETE_KIND, {
        "event_id": event["id"],
        "summary": event.get("summary", "(no title)"),
        "start_iso": _event_start(event),
        "end_iso": _event_end(event),
        **binding(connection),
    }, ttl)
    return drafts.shown(
        f"Found \"{event.get('summary', '(no title)')}\", {when_text(_event_start(event), _event_end(event))}. Delete it?", item)


@explain_errors
async def delete_event(action: PendingAgentAction, session: AsyncSession, user_id: uuid.UUID) -> tuple[str, dict[str, Any] | None]:
    """The confirmed deletion (waiting/drafts.py): deletes the real event."""
    service, connection = await authed_service(user_id, "calendar", "v3", draft=action.payload)
    if service is None:
        return await not_connected_message(user_id, connection)

    await submit(service.events().delete(calendarId="primary", eventId=action.payload["event_id"]), action, session)

    action.status = PendingActionStatus.EXECUTED
    action.executed_result = {"event_id": action.payload["event_id"]}
    await session.commit()
    return f"Deleted the event: {action.payload['summary']}.", None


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
@explain_errors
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
    services, broken = await authed_services(user_id, "calendar", "v3")
    if not services:
        return await not_connected_message(user_id, broken)
    service = services[0][0]          # the primary calendar's zone, if they set none

    # The user's own zone if they set one, else the calendar's (part of
    # every events.list answer).
    tz_name = await stored_timezone(user_id)
    if not tz_name:
        probe = await execute(service.events().list(calendarId="primary", maxResults=1))
        tz_name = probe.get("timeZone") or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz, tz_name = ZoneInfo("UTC"), "UTC"
    range_start = datetime.combine(first_day, time.min, tz)
    range_end = datetime.combine(last_day + timedelta(days=1), time.min, tz)
    events: list[dict[str, Any]] = []
    for each, _ in services:           # busy on any of their calendars is busy (W-012)
        page_token = None
        while True:
            page = await execute(each.events().list(
                calendarId="primary", timeMin=range_start.isoformat(), timeMax=range_end.isoformat(),
                singleEvents=True, orderBy="startTime", maxResults=250, pageToken=page_token,
            ))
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
@explain_errors
async def draft_respond_to_invite(
    event_query: str, response: Literal["accepted", "declined", "tentative"], config: RunnableConfig,
) -> tuple[str, dict[str, Any] | None]:
    """Draft the user's answer to a calendar invite someone else sent -
    accept, decline, or maybe (tentative). This does NOT answer yet - it
    looks the invite up and asks the user to confirm. event_query is free
    text identifying the event (title words, organizer, location), looked
    up live among upcoming events. It is shown with Yes / No; the user's answer is carried out without you.
    For the user's OWN events use draft_update_event / draft_delete_event.
    """
    user_id = config["configurable"]["user_id"]
    services, broken = await authed_services(user_id, "calendar", "v3")
    if not services:
        return await not_connected_message(user_id, broken)
    found = await _find_single_event(services, event_query)
    if isinstance(found, str):
        return found, None
    event, connection = found
    if missing := missing_write_permission(connection, "calendar"):
        return await not_connected_message(user_id, missing)
    if (event.get("organizer") or {}).get("self") or with_own_response(event.get("attendees") or [], response) is None:
        return "That's the user's own event, not an invite from someone else - nothing to accept or decline.", None

    ttl = get_settings().agent.pending_action_ttl_minutes
    item = await create_pending_action(user_id, _RSVP_KIND, {
        "event_id": event["id"], "summary": event.get("summary", "(no title)"),
        "start_iso": _event_start(event), "end_iso": _event_end(event), "response": response,
        **binding(connection),
    }, ttl)
    organizer = (event.get("organizer") or {}).get("email", "the organizer")
    return drafts.shown(
        f"Found \"{event.get('summary', '(no title)')}\", {when_text(_event_start(event), _event_end(event))}, from {organizer}. "
        f"{_RESPONSE_WORDS[response].capitalize()} it?", item)


@explain_errors
async def respond_to_invite(action: PendingAgentAction, session: AsyncSession, user_id: uuid.UUID) -> tuple[str, dict[str, Any] | None]:
    """The confirmed invite answer (waiting/drafts.py): sends it to the organizer."""
    service, connection = await authed_service(user_id, "calendar", "v3", draft=action.payload)
    if service is None:
        return await not_connected_message(user_id, connection)

    payload = action.payload
    event = await execute(service.events().get(calendarId="primary", eventId=payload["event_id"]))
    attendees = with_own_response(event.get("attendees") or [], payload["response"])
    if attendees is None:
        return "You're no longer on that invite, so there's nothing to answer.", None
    await submit(service.events().patch(
        calendarId="primary", eventId=payload["event_id"], body={"attendees": attendees}, sendUpdates="all",
    ), action, session)

    action.status = PendingActionStatus.EXECUTED
    action.executed_result = {"event_id": payload["event_id"], "response": payload["response"]}
    await session.commit()
    done = {"accepted": "Accepted", "declined": "Declined", "tentative": "Replied maybe to"}[payload["response"]]
    return f"{done} \"{payload['summary']}\".", None
