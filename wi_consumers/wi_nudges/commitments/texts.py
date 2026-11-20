"""Every word the user sees for a commitment suggestion. The name comes from the
email's header and the quote is the user's own sentence, copied exactly (both
validated before they get here), so nothing in these messages is model-written.
Text that looks like money or health is shown generically (spec 5.4).
"""
from datetime import UTC, date, datetime, timezone
from typing import List, Optional
from zoneinfo import ZoneInfo

from .. import presentation
from ..deadlines import texts as dl
from ..deadlines.plan import ReminderPlan

CATEGORY = "commitment"
QUOTE_IN_QUESTION = 160
QUOTE_IN_DETAILS = 300
TEMPLATE_QUOTE = 150

DISCLOSURE = ' I noticed this in an email you sent. Say "stop suggesting promises" any time.'
SUPPRESSED_REPLY = 'Got it. No more suggestions about things you promised in email. Say "suggest promises again" to turn them back on.'
RESTORED_REPLY = "Okay, I'll suggest reminders for things you promise in email again."
RESTORED_DEADLINES_REPLY = "Okay, I'll suggest reminders for deadlines in your email again."
SUPPRESSED_DEADLINES_REPLY = 'Got it. No more suggestions about deadlines in your email. Say "suggest deadlines again" to turn them back on.'


def _sent_date(day: date) -> str:
    return f"{day:%a}, {day:%b} {day.day}"


def _local(moment: datetime | None, tz: str | None) -> datetime | None:
    if moment is None:
        return None
    moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return moment.astimezone(ZoneInfo(tz)) if tz else moment


def sent_day(received: datetime | None, tz: str | None) -> date | None:
    local = _local(received, tz)
    return local.date() if local else None


def quote_text(evidence: str | None, limit: int) -> str:
    return presentation.truncate(presentation.clean_title(evidence or ""), limit)


def _who(counterparty: str | None, subject: str | None) -> str:
    """"Sarah" or, when the person is unclear, "about “Proposal”"."""
    if counterparty:
        return presentation.truncate(presentation.clean_title(counterparty), 60)
    return f"about “{presentation.truncate(presentation.clean_title(subject or '(no subject)'), 80)}”"


def _due_clause(due: date, phrase: str | None) -> str:
    base = f"That looks due {dl._long_date(due)}"
    return f"{base} (I read “{phrase}” as by that day)." if phrase else f"{base}."


def question(  # noqa: PLR0913 - keyword-only message slots, filled from one shared dict
    *, sent: date | None, counterparty: str | None, subject: str | None, evidence: str | None, due: date,
    phrase: str | None, plan: ReminderPlan, zone: str | None, sensitive: bool, disclose: bool = False,
) -> str:
    hint = dl.ZONE_FIX_HINT if zone else ""
    ask = f"Want a reminder {dl.when(plan, zone)}{hint}? Reply YES, NO or DETAILS."
    if sensitive:
        text = f"An email you sent says you'd do something by {dl._long_date(due)}. {ask}"
    else:
        on = f"On {_sent_date(sent)} " if sent else "Recently "
        text = (
            f"{on}you emailed {_who(counterparty, subject)}: “{quote_text(evidence, QUOTE_IN_QUESTION)}” "
            f"{_due_clause(due, phrase)} {ask}"
        )
    return text + (DISCLOSURE if disclose else "")


def details(  # noqa: PLR0913 - keyword-only message slots
    *, received: datetime | None, tz: str | None, counterparty: str | None, subject: str | None,
    evidence: str | None, due_expression: str | None, due: date, plan: ReminderPlan, zone: str | None,
) -> str:
    local = _local(received, tz)
    when_sent = f", sent {_sent_date(local.date())} at {dl._time(local)}" if local else ""
    to = f" to {presentation.truncate(presentation.clean_title(counterparty), 60)}" if counterparty else ""
    subj = f", subject “{presentation.truncate(presentation.clean_title(subject or ''), 80)}”" if subject else ""
    quote = f" You wrote: “{quote_text(evidence, QUOTE_IN_DETAILS)}”" if evidence else ""
    read = f" I read “{presentation.truncate(due_expression or '', 60)}” as {dl._long_date(due)}." if due_expression else ""
    return f"Email{to}{subj}{when_sent}.{quote}{read} Want a reminder {dl.when(plan, zone)}? Reply YES or NO."


def title_base(counterparty: str | None, subject: str | None) -> str:
    """"Follow up with Sarah" or, when the person is unclear, Follow up on "Proposal"."""
    if counterparty:
        return f"Follow up with {presentation.truncate(presentation.clean_title(counterparty), 60)}"
    return f"Follow up on \"{presentation.truncate(presentation.clean_title(subject or '(no subject)'), 60)}\""


def reminder_title(action: str | None, due: date) -> str:
    return f"{action or 'Follow up'}, due {dl.short_date(due)}"


def template_params(  # noqa: PLR0913 - keyword-only template slots, filled from the same dict as question()
    *, sent: date | None, counterparty: str | None, subject: str | None, evidence: str | None, due: date,
    plan: ReminderPlan, zone: str | None, sensitive: bool,
) -> list[str]:
    if sensitive:
        return [presentation.sanitize_template_param(dl._long_date(due)), presentation.sanitize_template_param(dl.when(plan, zone))]
    return [
        presentation.sanitize_template_param(_sent_date(sent) if sent else "recently"),
        presentation.sanitize_template_param(_who(counterparty, subject)),
        presentation.sanitize_template_param(f"“{quote_text(evidence, TEMPLATE_QUOTE)}”"),
        presentation.sanitize_template_param(dl.when(plan, zone)),
    ]


def why(title: str, counterparty: str | None, received: datetime | None, tz: str | None, evidence: str | None, said_yes: str) -> str:  # noqa: PLR0913 - one message's slots; tests call it positionally
    local = _local(received, tz)
    to = f" to {presentation.truncate(counterparty, 60)}" if counterparty else ""
    sent = f" on {local:%b} {local.day}" if local else ""
    quote = f" (“{quote_text(evidence, 160)}”)" if evidence else ""
    return f"I suggested \"{title}\" after an email you sent{to}{sent}{quote}, and you said yes {said_yes}."
