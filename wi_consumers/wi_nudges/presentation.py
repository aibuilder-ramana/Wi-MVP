"""Everything the user reads: confirmation and list text, the buttons on
each message, the Private/Detailed lock-screen rendering, and the
sanitising of user-written text before it goes into a template variable.
Pure functions - no I/O.
"""
import re
import unicodedata
from datetime import date, datetime
from typing import Iterable, List, Optional, TypedDict
from zoneinfo import ZoneInfo

from . import payloads
from .recurrence import RecurrenceRule, describe
from .schemas import ButtonSpec

MAX_LIST_ITEMS = 5
MAX_TITLE_IN_REPLY = 120
MAX_TEMPLATE_PARAM = 60
PRIVATE_PARAM = "something you asked me to remind you about"
PRIVATE_BODY = "You have a reminder from Wi. Tap Ask Wi to see it."

_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


# ------------------------------------------------------------ text hygiene

def _is_extender(char: str) -> bool:
    """Characters that must stay attached to the one before them."""
    return (
        unicodedata.combining(char) > 0
        or char in ("‍", "️", "︎")
        or "\U0001f3fb" <= char <= "\U0001f3ff"
    )


def truncate(text: str, limit: int) -> str:
    """Cuts to `limit` characters with an ellipsis, never splitting an
    emoji / combining sequence in half."""
    if len(text) <= limit:
        return text
    cut = limit - 1
    while cut > 0 and (_is_extender(text[cut]) or text[cut - 1] == "‍"):
        cut -= 1
    return text[:cut].rstrip() + "…"


def clean_title(title: str) -> str:
    return re.sub(r"\s+", " ", title or "").strip()


def sanitize_template_param(text: str, limit: int = MAX_TEMPLATE_PARAM) -> str:
    """WhatsApp rejects a template parameter containing newlines, tabs or
    runs of 4+ spaces, and over-long values. User-written titles can have
    all three."""
    cleaned = "".join(" " if unicodedata.category(c) in ("Cc", "Cf") and c not in ("‍",) else c for c in (text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return truncate(cleaned, limit) or "a reminder"


# ------------------------------------------------------------- formatting

def tz_abbreviation(local_dt: datetime) -> str:
    return local_dt.tzname() or ""


def format_date(day: date) -> str:
    return f"{_WEEKDAYS[day.weekday()]} {_MONTHS[day.month - 1]} {day.day}"


def format_when(due_utc: datetime, tz_name: str, now_utc: datetime, zone: bool = True) -> str:
    """"tomorrow at 3:00 PM PDT" / "Mon Nov 2 at 3:00 PM PDT". The zone is
    kept in confirmations so a misread phrase is visible, and left out
    (zone=False) where it would only repeat the user's own zone."""
    tz = ZoneInfo(tz_name)
    local = due_utc.astimezone(tz)
    today = now_utc.astimezone(tz).date()
    hour12 = local.hour % 12 or 12
    clock = f"{hour12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
    if zone:
        clock = f"{clock} {tz_abbreviation(local)}".strip()
    date_label = f"{_WEEKDAYS[local.weekday()]} {_MONTHS[local.month - 1]} {local.day}"
    if local.year != today.year:
        date_label += f", {local.year}"
    delta_days = (local.date() - today).days
    if delta_days == 0:
        return f"today at {clock}"
    if delta_days == 1:
        return f"tomorrow at {clock}"
    if delta_days == -1:
        return f"yesterday at {clock}"
    return f"{date_label} at {clock}"


# ---------------------------------------------------------------- buttons

def fire_buttons(kind: str, occurrence_id: str) -> list[ButtonSpec]:
    primary = ("Done", "done") if kind == "todo" else ("Got it", "ack")
    return [
        ButtonSpec(id=payloads.encode(primary[1], occurrence_id), title=primary[0]),
        ButtonSpec(id=payloads.encode("snz", occurrence_id), title="Snooze"),
        ButtonSpec(id=payloads.encode("ask", occurrence_id), title="Ask Wi"),
    ]


def snooze_buttons(occurrence_id: str, recurring: bool) -> list[ButtonSpec]:
    third = (
        ButtonSpec(id=payloads.encode("skip", occurrence_id), title="Skip this one")
        if recurring else
        ButtonSpec(id=payloads.encode("snzto", occurrence_id, "pick"), title="Pick a time")
    )
    return [
        ButtonSpec(id=payloads.encode("snzto", occurrence_id, "1h"), title="In 1 hour"),
        ButtonSpec(id=payloads.encode("snzto", occurrence_id, "tm9"), title="Tomorrow 9 AM"),
        third,
    ]


def confirm_buttons(pending_id: str, yes_title: str = "Yes", no_title: str = "No") -> list[ButtonSpec]:
    return [
        ButtonSpec(id=payloads.encode("cf", pending_id, "y"), title=yes_title),
        ButtonSpec(id=payloads.encode("cf", pending_id, "n"), title=no_title),
    ]


def undo_button(occurrence_id: str) -> list[ButtonSpec]:
    return [ButtonSpec(id=payloads.encode("undo", occurrence_id), title="Undo")]


# ----------------------------------------------------------- reminder text

def reminder_body(
    title: str, kind: str, privacy_mode: str, due_text: str | None = None, refire: bool = False,
) -> str:
    """The text of a fired reminder. Private mode never includes the
    reminder text - the user taps Ask Wi to see it."""
    if privacy_mode == "private":
        return PRIVATE_BODY
    title = truncate(clean_title(title), MAX_TITLE_IN_REPLY)
    if kind == "event":
        body = f"📅 Heads up: {title}"
        return body + (f"\n{due_text}" if due_text else "")
    body = f"⏰ Reminder: {title}"
    if refire and due_text:
        body += f"\n(was due {due_text})"
    return body


def template_params(title: str, privacy_mode: str) -> list[str]:
    if privacy_mode == "private":
        return [PRIVATE_PARAM]
    return [sanitize_template_param(title)]


# ----------------------------------------------------------- reply texts

def created_text(  # noqa: PLR0913 - one message's slots; tests call it positionally
    title: str, due_text: str, recurrence: RecurrenceRule | None, assumptions: Iterable[str],
    timezone_note: str | None = None, ends_text: str | None = None, kind: str = "todo",
) -> str:
    title = truncate(clean_title(title), MAX_TITLE_IN_REPLY)
    if kind == "task":
        # A scheduled task: Wi does it at that time and sends the result.
        when = f"{describe(recurrence)}, starting {due_text}" if recurrence else due_text
        text = f"Scheduled - {when}, I'll do this and send you the result: \"{title}\"."
        if recurrence and ends_text:
            text += f" It ends {ends_text}."
    elif recurrence:
        text = f"Reminder set - I'll remind you about \"{title}\" {describe(recurrence)}, starting {due_text}."
        if ends_text:
            text += f" It ends {ends_text}."
    else:
        text = f"Reminder set - I'll remind you about \"{title}\" {due_text}."
    notes = [n for n in assumptions if n]
    if notes:
        text += f" ({'; '.join(notes)})"
    if timezone_note:
        text += f"\n{timezone_note}"
    return text


class ListItem(TypedDict):
    """One reminder in a list reply, already rendered."""

    title: str
    line: str


def list_text(items: list[ListItem], total: int) -> str:
    """items: {"title", "line"} already ordered; at most MAX_LIST_ITEMS."""
    if not items:
        return "You have no open reminders. Tell me what to remind you about and when."
    header = "You have 1 reminder:" if total == 1 else f"You have {total} reminders:"
    blocks = [f"{index}. {truncate(clean_title(item['title']), 80)}\n   {item['line']}" for index, item in enumerate(items, 1)]
    text = header + "\n\n" + "\n".join(blocks)
    if total > len(items):
        text += f"\n...and {total - len(items)} more."
    if total == 1:
        # With one reminder a number is noise - the commands act on the one shown (see list_nudges).
        return text + "\n\nReply \"done\", \"cancel\" or \"move to 5pm\"."
    return text + "\n\nReply \"done 1\", \"cancel 2\" or \"move 1 to 5pm\"."
