"""Every word the user sees for a deadline suggestion.

Privacy: the question the user answers (a plain WhatsApp message) names the
sender and the amount so they can say yes or no without opening anything -
the user asked for this. The template variables (not yet approved) still carry
only the KIND of thing and the dates. The account reference and the quoted
sentence appear only in the Details reply, which the user asks for.
"""
from datetime import date, datetime
from typing import Optional

from .. import presentation
from .plan import ReminderPlan

NUDGE_PENDING_KIND = "nudge_deadline_suggestion"


def _time(local: datetime) -> str:
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


def _long_date(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}"


def short_date(day: date) -> str:
    return f"{day:%a} {day:%b} {day.day}"


URGENT = {"today": "a payment due today", "overdue": "an overdue payment", "failed": "a payment that did not go through"}


def what(kind: str | None, due: date) -> str:
    """"a payment due Friday, November 14" / "a deadline on Friday, November 14" / "an overdue payment"."""
    if kind in URGENT:
        return URGENT[kind]
    return f"a payment due {_long_date(due)}" if kind == "payment" else f"a deadline on {_long_date(due)}"


def _with_amount(text: str, amount: str | None) -> str:
    """"a payment due X" -> "a payment of $84.20 due X"; "an overdue payment" -> "an overdue payment of $84.20"."""
    if not amount:
        return text
    if text.startswith("a payment "):
        return f"a payment of {amount} " + text[len("a payment "):]
    if text.endswith(" payment"):
        return f"{text} of {amount}"
    return f"{text} ({amount})"


def _from(sender: str | None) -> str:
    name = presentation.truncate(presentation.clean_title(sender), 40) if sender else ""
    return f" from {name}" if name else ""


def when(plan: ReminderPlan, zone: str | None = None) -> str:
    """"on Thursday, November 13 at 9:00 AM" / "this evening at 6:00 PM". `zone`
    (a friendly name such as "Pacific") is added only when the stored time zone is
    not one the user confirmed, so a wrong guess is visible and fixable."""
    suffix = f" {zone} time" if zone else ""
    if plan.style == "evening":
        return f"this evening at {_time(plan.remind_local)}{suffix}"
    return f"on {_long_date(plan.remind_local.date())} at {_time(plan.remind_local)}{suffix}"


ZONE_FIX_HINT = ' (say "change my time zone" if that is wrong)'


def parse_alt(raw: str | None) -> date | None:
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def choose_question(  # noqa: PLR0913 - one message's slots; tests call it positionally
    kind: str | None, written: str | None, first: date, second: date,
    sender: str | None = None, amount: str | None = None,
) -> str:
    """An email whose date is ambiguous ("12/11/2026"): ask which, never guess."""
    thing = "payment" if kind == "payment" else "deadline"
    return (
        f"An email{_from(sender)} says you have {_with_amount('a ' + thing, amount) if amount and thing == 'payment' else 'a ' + thing} due {written or 'on a date written as numbers'}, which could be "
        f"{_long_date(first)} or {_long_date(second)}. Which one? Reply 1 for {short_date(first)}, "
        f"2 for {short_date(second)}, or NO to skip."
    )


def details_choose(sender: str | None, received: datetime | None, evidence: str | None, first: date, second: date) -> str:
    source = f"{presentation.truncate(sender, 60)} email" if sender else "email"
    arrived = f" received {received:%b} {received.day}" if received else ""
    quote = f" It says: \"{presentation.truncate(presentation.clean_title(evidence), 300)}\"" if evidence else ""
    return (f"This came from an {source}{arrived}.{quote} The date is written as numbers, so it could be "
            f"{_long_date(first)} or {_long_date(second)}. Reply 1 for {short_date(first)}, 2 for {short_date(second)}, or NO to skip.")


CHOOSE_AGAIN = "Which date is it? Reply 1 for the earlier one, 2 for the later one, or NO to skip."


def question(  # noqa: PLR0913 - one message's slots; tests call it positionally
    kind: str | None, due: date, plan: ReminderPlan, zone: str | None = None, written: str | None = None,
    sender: str | None = None, amount: str | None = None,
) -> str:
    """`written` is a numeric date that was read by the sender's convention ("12/11/2026"): said aloud so a
    wrong reading is easy to spot."""
    hint = ZONE_FIX_HINT if zone else ""
    if written and written.startswith("~"):
        note = f" (The email says \u201c{written[1:]}\u201d, so I used {_long_date(due)}.)"       # a vague period, resolved to its earliest day
    else:
        note = f" (The email writes the date as {written}.)" if written else ""
    return (
        f"An email{_from(sender)} says you have {_with_amount(what(kind, due), amount)}.{note} Want a reminder {when(plan, zone)}{hint}? "
        "Reply YES or NO."
    )


def details(
    sender: str | None, received: datetime | None, evidence: str | None, plan: ReminderPlan,
    zone: str | None = None,
) -> str:
    source = f"{presentation.truncate(sender, 60)} email" if sender else "email"
    arrived = f" received {received:%b} {received.day}" if received else ""
    quote = f" It says: \"{presentation.truncate(presentation.clean_title(evidence), 300)}\"" if evidence else ""
    return f"This came from an {source}{arrived}.{quote} Want a reminder {when(plan, zone)}? Reply YES or NO."


def accepted(plan: ReminderPlan, zone: str | None = None) -> str:
    return f"Done. I'll remind you {when(plan, zone)}."


DECLINED = "Okay, no reminder."
TOO_LATE = "That one is too close to its deadline for me to set a reminder."
REPLACED = "That question is out of date - I've seen a newer email about it, so I dropped it."
EXPIRED = "That question has expired - if you still want a reminder, just ask me."


def template_params(kind: str | None, due: date, plan: ReminderPlan, zone: str | None = None) -> list[str]:
    return [what(kind, due), when(plan, zone)]


def title_base(kind: str | None, sender: str | None) -> str:
    """"Payment to Acme Electric" / "Deadline from Lincoln School" - built
    from the sender, never from model-written text."""
    name = presentation.truncate(presentation.clean_title(sender or ""), 60)
    if kind in ("payment", *URGENT):
        return f"Payment to {name}" if name else "Payment"
    return f"Deadline from {name}" if name else "Deadline"


def reminder_title(kind: str | None, sender: str | None, amount_text: str | None, due: date) -> str:
    """The stored title. Shown only when the user taps Ask Wi, because the
    reminder is private."""
    base = title_base(kind, sender)
    if amount_text:
        base = f"{base} ({amount_text})"
    if kind == "today":
        return f"{base}, due today ({short_date(due)})"
    if kind == "overdue":
        return f"{base}, overdue - pay it now"
    if kind == "failed":
        return f"{base} did not go through - check it ({short_date(due)})"
    return f"{base}, due {short_date(due)}"


def why(title: str, sender: str | None, received: datetime | None, said_yes: str) -> str:
    """The answer to "why did you remind me?" for a reminder that came from
    a suggestion - the user asked, so naming the sender is fine here."""
    source = f"an email from {presentation.truncate(sender, 60)}" if sender else "an email"
    arrived = f" (received {received:%b} {received.day})" if received else ""
    return f"I suggested \"{title}\" after {source}{arrived} mentioned the deadline, and you said yes {said_yes}."
