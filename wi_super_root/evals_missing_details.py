"""Evals for a tool's missing details answered in code (agent/clarify/):
the user answers "What should the email say?" / "When should it be?" and
one narrow fast-model call fills the fields (missing_details.fill); the
use case's settle() then decides - draft, ask once more, or the agent.
NOT run in CI or on PRs (no live evals); run by hand when a fill prompt
or the model changes:

    python3 -m wi_super_root.evals_missing_details

Each case runs the real fill call and the real settle() (no database). It
passes when the outcome matches and the fields hold what they must:
the recipient, words in the body / title, the event's day and time
(relative to today, in the case's time zone). The anti-invention rule is
checked too: content or a time the user never wrote is never used.
"""
import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from wi_super_root.agent.clarify import calendar as calendar_clarify
from wi_super_root.agent.clarify import email as email_clarify
from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.clarify.missing_details import Settled, Waiting

USER_ID = uuid.UUID("d15247a2-f4da-468b-b3f0-a7d377653d6a")
ZONE = "Asia/Kolkata"


@dataclass(frozen=True)
class Case:
    name: str
    kind: str                         # email | calendar
    waiting: Waiting
    outcome: str                      # draft | ask | agent
    to: str = ""                      # email: the recipient exactly
    body_has: tuple[str, ...] = ()    # email: words the body must contain
    summary_has: tuple[str, ...] = () # calendar: words the title must contain
    days_ahead: int | None = None     # calendar: the start's day, from today in ZONE
    weekday: int | None = None        # ... or its weekday (Monday 0), within the next 7 days
    at: str = ""                      # calendar: the start's local time, "HH:MM"
    needs: tuple[str, ...] = ()       # ask: the details still asked for


def email(request: str, asked: str, reply: str, known: dict[str, str] | None = None, again: bool = False) -> Waiting:
    return Waiting(email_clarify.TOOL, "the email", request, asked, known or {}, again, reply)


def event(request: str, asked: str, reply: str, known: dict[str, str] | None = None, again: bool = False) -> Waiting:
    return Waiting(calendar_clarify.TOOL, "the calendar event", request, asked, known or {}, again, reply)


WHAT = "What should the email say?"
WHO = "Who should the email go to?"
BOTH = "For the email, I need:\n1. Who should the email go to?\n2. What should the email say?"
WHEN = "When should it be - which day and time?"
WHAT_FOR = "What's it for - a call, a meeting, something else?"
LANDLORD = {"to": "landlord@example.com"}

CASES = [
    # --- email: the content ---------------------------------------------------------------
    Case("content given", "email", email("Send an email to my landlord", WHAT, "say the rent will be 3 days late", LANDLORD),
         "draft", to="landlord@example.com", body_has=("rent", "late")),
    Case("content in Hinglish", "email", email("mail my landlord", WHAT, "bolo rent 5 tareekh tak aayega", LANDLORD),
         "draft", to="landlord@example.com", body_has=("5",)),
    Case("long content", "email", email("email my landlord", WHAT,
         "tell him the kitchen tap is leaking since Monday and ask if a plumber can come this week", LANDLORD),
         "draft", to="landlord@example.com", body_has=("tap", "plumber")),
    Case("no content in the reply: ask again", "email", email("Send an email to my landlord", WHAT, "hmm", LANDLORD),
         "ask", needs=("body",)),
    Case("'send it' is not content", "email", email("Send an email to my landlord", WHAT, "just send it", LANDLORD),
         "ask", needs=("body",)),
    Case("email: second miss goes to the agent", "email",
         email("Send an email to my landlord", WHAT, "not sure", LANDLORD, again=True), "agent"),
    # --- email: the recipient ---------------------------------------------------------------
    Case("address given, content from the request", "email",
         email("email them that the meeting moved to 4pm", WHO, "ravi@example.com"), "draft",
         to="ravi@example.com", body_has=("4",)),
    Case("a name only: the agent looks it up", "email",
         email("email them that the meeting moved to 4pm", WHO, "Ravi"), "agent"),
    Case("both in one reply", "email", email("send an email", BOTH, "to asha@example.com - tell her the Goa trip is on"),
         "draft", to="asha@example.com", body_has=("goa",)),
    Case("address but no content: ask for the content", "email", email("send an email", BOTH, "asha@example.com"),
         "ask", needs=("body",)),
    Case("two addresses", "email", email("email them the agenda is shared", WHO, "ravi@example.com and asha@example.com"),
         "draft", body_has=("agenda",)),
    # --- calendar: the time ------------------------------------------------------------------
    Case("tomorrow at 3pm", "calendar", event("put a call with Ravi on my calendar", WHEN, "tomorrow at 3pm",
         {"summary": "Call with Ravi"}), "draft", summary_has=("Ravi",), days_ahead=1, at="15:00"),
    Case("a weekday and time", "calendar", event("add a dentist appointment", WHEN, "friday 10:30am",
         {"summary": "Dentist"}), "draft", weekday=4, at="10:30"),
    Case("day after tomorrow, evening clock", "calendar", event("block time for gym", WHEN, "day after tomorrow at 7pm",
         {"summary": "Gym"}), "draft", days_ahead=2, at="19:00"),
    Case("a day but no time: ask", "calendar", event("put a call with Ravi on my calendar", WHEN, "tomorrow",
         {"summary": "Call with Ravi"}), "ask", needs=("start_iso",)),
    Case("vague: ask", "calendar", event("put a call with Ravi on my calendar", WHEN, "sometime next week",
         {"summary": "Call with Ravi"}), "ask", needs=("start_iso",)),
    Case("in the past: the agent asks", "calendar", event("put a call with Ravi on my calendar", WHEN, "yesterday at 3pm",
         {"summary": "Call with Ravi"}), "agent"),
    Case("event: second miss goes to the agent", "calendar", event("put a call with Ravi on my calendar", WHEN, "not sure yet",
         {"summary": "Call with Ravi"}, again=True), "agent"),
    # --- calendar: what it is ---------------------------------------------------------------------
    Case("what it is, time already said", "calendar",
         event("add something tomorrow at 11am", WHAT_FOR, "dentist checkup", {"when": "tomorrow at 11am"}),
         "draft", summary_has=("dentist",), days_ahead=1, at="11:00"),
    Case("what and when in one reply", "calendar", event("add something to my calendar", WHAT_FOR,
         "standup with the team tomorrow 9:30am"), "draft", summary_has=("standup",), days_ahead=1, at="09:30"),
    Case("what it is but no time: ask for the time", "calendar", event("add something to my calendar", WHAT_FOR,
         "a call with my manager"), "ask", summary_has=("manager",), needs=("start_iso",)),
    Case("an invitee in the reply", "calendar", event("set up a sync", WHEN, "tomorrow 4pm with priya@example.com",
         {"summary": "Sync"}), "draft", days_ahead=1, at="16:00"),
]


async def settle_case(case: Case, now: datetime) -> Settled | None:
    """The real fill call and the real settle(), as production runs them."""
    if case.kind == "email":
        filled = await missing_details.fill(USER_ID, email_clarify._SYSTEM, case.waiting.prompt(), email_clarify.FIELDS)
        return None if filled is None else email_clarify.settle(case.waiting, filled)
    zone = ZoneInfo(ZONE)
    filled = await missing_details.fill(USER_ID, calendar_clarify._SYSTEM,
                                        case.waiting.prompt(calendar_clarify.time_note(ZONE, now)), calendar_clarify.FIELDS)
    return None if filled is None else calendar_clarify.settle(case.waiting, filled, zone, now)


def passed(case: Case, got: Settled | None, now: datetime) -> bool:  # noqa: PLR0911 - one check per field
    if got is None or got.outcome != case.outcome:
        return False
    f: dict[str, Any] = got.fields
    if case.needs and tuple(d.key for d in got.needed) != case.needs:
        return False
    if case.to and f.get("to") != case.to:
        return False
    if any(w.lower() not in str(f.get("body", "")).lower() for w in case.body_has):
        return False
    if any(w.lower() not in str(f.get("summary", "")).lower() for w in case.summary_has):
        return False
    start = f.get("start")
    if case.at and (start is None or f"{start:%H:%M}" != case.at):
        return False
    if case.days_ahead is not None and (start is None or start.date() != (now + timedelta(days=case.days_ahead)).date()):
        return False
    return case.weekday is None or (start is not None and start.weekday() == case.weekday
                                    and 0 <= (start.date() - now.date()).days <= 7)


async def run(cases: list[Case] | None = None) -> list[tuple[Case, Settled | None, datetime]]:
    now = datetime.now(ZoneInfo(ZONE))
    return [(case, await settle_case(case, now), now) for case in cases or CASES]


def _show(got: Settled | None) -> str:
    if got is None:
        return "fill failed"
    fields = {k: (f"{v:%a %d %b %H:%M}" if isinstance(v, datetime) else v) for k, v in got.fields.items() if v}
    return f"{got.outcome} {fields}" + (f" needs={[d.key for d in got.needed]}" if got.needed else "")


def print_report(results: list[tuple[Case, Settled | None, datetime]]) -> int:
    count = 0
    for case, got, now in results:
        ok = passed(case, got, now)
        count += ok
        print(f"[{'PASS' if ok else 'FAIL'}] {case.name}: \"{case.waiting.reply}\" -> {_show(got)}"
              + ("" if ok else f"  (expected {case.outcome})"))
    print(f"\n{count}/{len(results)} missing-details cases passed")
    return count


if __name__ == "__main__":
    print_report(asyncio.run(run()))
