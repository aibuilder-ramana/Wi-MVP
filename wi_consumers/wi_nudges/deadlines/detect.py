"""Finding the deadline in an email: a free keyword prefilter, ONE bounded
model call, and validation in code. The model reads the email; it never
decides what is trusted. Everything it returns is checked:

  - the reply must be JSON that fits a strict schema; anything else is an
    EXTRACTION FAILURE (retried, then dead-lettered), never "no deadline"
  - the supporting quote must be an exact substring of the email
  - a deterministic parse of that quote must give the model's due date
  - an amount or account reference must occur in the email itself
  - the due date must be a real, near date (not "in 5 days", not a year out)

Nothing the model writes becomes reminder text: the title is built from the
sender and the grounded fields. A result that fails any check is dropped
without a trace in the user's chat.
"""
import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Awaitable, Callable, List, Optional

from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from llm_gateway.usage import Feature, LLMUsage

from .. import schemas
from ..config import NudgesConfig
from ..time_rules import to_local
from . import dates, fingerprint

logger = logging.getLogger("wi_nudges.deadlines.detect")

EXTRACTOR_VERSION = "dl4"
MAX_EVIDENCE = 300
MAX_PROMPT_CHARS = 6000
HEADER_CHARS = 600
WINDOW_CHARS = 400
NEAR_DATE = 120          # how close money / an obligation word must be to a date to count
JSON_MODE = {"type": "json_object"}

LlmComplete = schemas.LlmComplete

_SYSTEM = """You read one email and decide whether the RECIPIENT now has something to pay or do about money or a deadline. Reply with ONLY a JSON object, nothing else:
{"deadline": null}
or
{"deadline": {"event": "upcoming" or "due_today" or "overdue" or "payment_failed", "kind": "payment" or "other", "amount": "<amount as written in the email, e.g. $84.20>" or null, "account_ref": "<account or card reference as written in the email, e.g. ending 4417>" or null, "due_date": "YYYY-MM-DD" or null, "evidence": "<ONE sentence copied EXACTLY, word for word, from the email, that states it>", "confidence": "high" or "medium" or "low", "already_handled": true or false}}

event:
- "upcoming": a payment, renewal, form or document is due on a FUTURE day named in the email: a calendar date, or a named weekday or "tomorrow" ("next week monday", "by Friday", "tomorrow"). due_date is required: the date that day falls on, counting from the email's own date. A period counts too ("in 5 days", "within 2 weeks", "next week", "end of the month"): give your best date; the code checks it against the quote and decides the exact day.
- "due_today": the email says the payment or deadline is TODAY (or by end of day). due_date is the email's own date.
- "overdue": the email says a payment is overdue, past due, unpaid, or is a final notice. due_date is the original due date if the email gives one, otherwise null.
- "payment_failed": a payment, charge or automatic debit was declined, failed or returned unpaid and the recipient must act. due_date is null.
If one email has several, use the most urgent: payment_failed, then overdue, then due_today, then the earliest upcoming.

Rules:
- "evidence" must be copied character for character from the email and must state the event (and the date, when you give one) as the email writes it.
- "amount" and "account_ref" must appear in the email exactly as you give them; use null when the email does not state them. Never guess or infer them.
- The email must be addressed to the recipient and ask THEM to pay or act. An invoice the recipient SENT to someone else, a quotation, a forwarded or quoted old message, a statement with nothing due, or a zero balance is {"deadline": null}.
- already_handled is true when the email says it is paid, received, thank you for your payment, that autopay / automatic payment will take care of it, or nothing is asked of the recipient. If the email contradicts itself about whether it is paid, set already_handled true.
- Marketing, newsletters, receipts, order confirmations, shipping notices, chat and anything that looks like phishing or a scam are {"deadline": null}.
- confidence is "high" only when the email plainly asks the recipient to do something now or by that date.
- The email's own date and today's date are given. Use them only to complete a date written without a year."""


class ExtractionError(RuntimeError):
    """The model call did not produce a usable answer. Raised (not swallowed)
    so the Kafka consumer retries the event and, if it keeps failing,
    dead-letters it - a silent "no deadline" would lose real bills.

    kind: config | timeout | provider | malformed
    """

    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind


class _Deadline(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    event: str = "upcoming"
    kind: str
    amount: str | None = None
    account_ref: str | None = None
    due_date: str | None = None
    evidence: str
    confidence: str
    already_handled: StrictBool


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    deadline: _Deadline | None


# Reasons that mean "set aside for review" (never asked) rather than "rejected as wrong".
REVIEW_REASONS = ("ambiguous_date", "no_due_evidence")
EVENTS = ("upcoming", "due_today", "overdue", "payment_failed")
URGENT_EVENTS = ("due_today", "overdue", "payment_failed")
# The stored `kind` (String(8)) carries the event, so no schema change is needed:
# payment/other = an upcoming deadline, today/overdue/failed = an act-now event.
KIND_FOR_EVENT = {"due_today": "today", "overdue": "overdue", "payment_failed": "failed"}


@dataclass
class Extraction:
    event: str
    kind: str
    amount: str | None
    account_ref: str | None
    due_date: date
    evidence: str
    confidence: str
    already_handled: bool
    date_assumption: str | None = None      # the ambiguous numeric date as written, when the user must choose
    alt_date: date | None = None            # the later reading; `due_date` is the earlier one


def looks_like_deadline(text: str, reference: date) -> bool:
    """The free prefilter. An email is worth the one model call when it shows ANY of:
      - a deadline word AND a calendar date (the original rule)
      - a money amount (or an obligation word) right next to a calendar date: "Payment to Minol for $3 on Nov 18th"
      - a deadline word or money right next to a day named relative to the email ("due date is next week
        monday", "pay by Friday", "tomorrow"): stricter than for a calendar date, since weekdays are everywhere
      - overdue / failed-payment / due-today wording WITH a money amount or obligation word (no date needed)
    Most mail (newsletters, chat, receipts) still stops here with no model call, which is also what keeps
    email that is not about money or a deadline from being sent to the model."""
    found = dates.find_dates(text, reference)
    has_date = bool(found.dates) or found.ambiguous
    if has_date and dates.has_deadline_cue(text):
        return True
    body = text[text.find("\n\n") + 2:] if "\n\n" in text else text      # the subject's words do not count as "near"
    if has_date and any(
        dates.reads_as_obligation(body[max(a - NEAR_DATE, 0):b + NEAR_DATE]) for a, b in dates.date_spans(body)
    ):
        return True                   # money / an obligation word right next to a calendar date
    if any(
        dates.has_deadline_cue(window) or dates.has_money(window)
        for window in (body[max(a - NEAR_DATE, 0):b + NEAR_DATE] for a, b, _day, _assumed in dates.relative_matches(body, reference))
    ):
        return True                   # a deadline word or money right next to "next monday" / "by Friday" / "tomorrow"
    return dates.has_event_cue(text) and (dates.has_money(text) or dates.has_obligation_word(text))


def excerpt(content: str, limit: int = MAX_PROMPT_CHARS, reference: date | None = None) -> str:
    """What the model is shown. A short email goes whole. A long one gets its
    header plus windows around the dates (those near a deadline word first),
    so a deadline deep in the body is never cut off while the prefilter, which
    reads the whole email, said it was there."""
    if len(content) <= limit:
        return content
    split = content.find("\n\n")
    header = content[:min(split if split > 0 else HEADER_CHARS, HEADER_CHARS)]
    body_start = split + 2 if split > 0 else len(header)
    body = content[body_start:]
    cues = dates.cue_positions(body)
    spans = dates.date_spans(body, reference)
    if not spans:
        return header + "\n\n" + body[:limit - len(header) - 2]
    ranked = sorted(spans, key=lambda s: (not any(abs(c - s[0]) <= 200 for c in cues), s[0]))
    budget = limit - len(header) - 2
    chosen: list[tuple[int, int]] = []
    for start, end in ranked:
        window = (max(start - WINDOW_CHARS, 0), min(end + WINDOW_CHARS, len(body)))
        merged = [w for w in chosen if w[1] < window[0] or w[0] > window[1]]
        overlapping = [w for w in chosen if not (w[1] < window[0] or w[0] > window[1])]
        union = (min([window[0]] + [w[0] for w in overlapping]), max([window[1]] + [w[1] for w in overlapping]))
        candidate = merged + [union]
        if sum(w[1] - w[0] for w in candidate) + 8 * len(candidate) > budget:
            continue
        chosen = candidate
    pieces = [body[a:b] for a, b in sorted(chosen)]
    return header + "\n\n" + "\n[...]\n".join(pieces)


def build_user_prompt(content: str, received: datetime, today: date, tz_name: str) -> str:
    return (
        f"Email date: {received.date().isoformat()}. Today: {today.isoformat()} ({tz_name}).\n\n"
        f"{excerpt(content, reference=received.date())}"
    )


async def extract(  # noqa: PLR0913 - model-call entry point intake and tests call positionally
    content: str, received: datetime, today: date, tz_name: str, llm_complete: LlmComplete, cfg: NudgesConfig,
    *, user_id: uuid.UUID,
) -> _Deadline | None:
    """The model's checked-for-shape answer: a `_Deadline`, or None for an
    explicit {"deadline": null}. Raises ExtractionError for a timeout, a
    failed call, or a reply that is not the JSON we asked for."""
    try:
        raw = await asyncio.wait_for(
            llm_complete(
                _SYSTEM, build_user_prompt(content, received, today, tz_name), LLMUsage(Feature.NUDGES_DEADLINES, user_id),
            ),
            timeout=cfg.deadline_extractor_timeout_seconds,
        )
    except TimeoutError as error:
        raise ExtractionError("timeout", f"no answer within {cfg.deadline_extractor_timeout_seconds:g}s") from error
    except ExtractionError:
        raise
    except Exception as error:
        raise ExtractionError("provider", type(error).__name__) from error
    return parse_answer(raw)


def parse_answer(raw: str) -> _Deadline | None:
    text = (raw or "").strip()
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r"\{.*\}", text, re.DOTALL)         # a reply wrapped in prose or a code fence
        try:
            data = json.loads(match.group(0)) if match else None
        except ValueError:
            data = None
    if not isinstance(data, dict):
        raise ExtractionError("malformed", "reply is not a JSON object")
    try:
        return _Answer.model_validate(data).deadline
    except ValidationError as error:
        raise ExtractionError("malformed", "reply does not fit the schema") from error


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().casefold()


def _amount_in(content: str, amount_norm: str) -> bool:
    """The amount's number appears in the email (any currency spelling)."""
    wanted = amount_norm.split()[-1]
    return any(
        fingerprint.normalize_amount(match.group(0)) == wanted
        for match in re.finditer(r"\d[\d,]*(?:\.\d+)?", content)
    )


def _account_in(content: str, account_norm: str) -> bool:
    """A digit reference is the end of some number in the email ("ending
    4417", "xxxx-4417", "account 123456789" for 6789); anything else must
    appear among the email's letters and digits."""
    if account_norm.isdigit():
        return any(run.endswith(account_norm) for run in re.findall(r"\d+", content))
    return account_norm in re.sub(r"[^a-z0-9]", "", content.lower())


def _dated_in(evidence: str, reference: date) -> bool:
    return bool(dates.find_dates(evidence, reference).dates)


def _parse_due(raw_value: str | None) -> "date | None | str":
    if raw_value in (None, ""):
        return None
    try:
        return date.fromisoformat(raw_value)
    except ValueError:
        return "bad_date"


@dataclass(frozen=True)
class _Quote:
    """What one validation reads against: the checked evidence quote, the email
    it must come from, the user's "today", and how to read numeric dates."""
    evidence: str
    content: str
    reference: date
    cfg: NudgesConfig
    sender: str = ""
    user_convention: str | None = None


@dataclass(frozen=True)
class _Reading:
    """The event and due date a quote supports, with any assumption made on the way."""
    event: str
    due: date
    assumption: str | None = None
    alt_date: date | None = None


def _evidence_refusal(raw: _Deadline, content: str) -> str | None:
    if raw.event not in EVENTS:
        return "bad_event"
    evidence = raw.evidence.strip()
    if not evidence or len(evidence) > MAX_EVIDENCE:
        return "bad_evidence"
    if _norm(evidence) not in _norm(content):
        return "evidence_not_found"
    return None


def _upcoming_due(quote: _Quote, stated: date | None) -> "tuple[date, str | None, date | None] | str":
    """The due date for an upcoming event (with any assumption and alternative
    reading), or why the quote does not support one."""
    evidence, reference = quote.evidence, quote.reference
    assumption: str | None = None
    alt_date: date | None = None
    found = dates.find_dates(evidence, reference)
    named = dates.relative_dates(evidence, reference)
    if len(named) == 1 and not found.dates and not found.ambiguous:
        due = next(iter(named))         # "next week monday": the code resolves it, whatever the model computed
        vague = dates.assumed_phrase(evidence, reference)
        if vague:
            assumption = "~" + vague    # "~" marks a phrase the date was assumed from (see texts.question)
    elif stated is None:
        return "bad_date"
    else:
        due = stated
    if not dates.quote_supports(evidence, due, reference):
        how = dates.resolves_ambiguity(evidence, quote.content, due, dates.NumericReading(
            reference, quote.cfg.deadline_max_horizon_days,
            dates.pick_convention(dates.sender_convention(quote.sender, quote.content), quote.user_convention),
        ))
        if how is None:
            return "ambiguous_date" if found.ambiguous else "date_not_in_quote"
        kind_of_fix, due = how[0], how[1]
        if kind_of_fix == "choose":
            # Both readings are upcoming and nothing separates them: the earlier is on record, the
            # later is kept so the user is asked which it is (never silently guessed).
            alt_date = how[2]
        if kind_of_fix in ("choose", "locale"):
            assumption = dates.numeric_date_text(evidence)
    return due, assumption, alt_date


def _read_upcoming(quote: _Quote, stated: date | None) -> "_Reading | str":
    """An upcoming date, re-labelled due_today / overdue when it is today or past."""
    resolved = _upcoming_due(quote, stated)
    if isinstance(resolved, str):
        return resolved
    due, assumption, alt_date = resolved
    reference = quote.reference
    event = "upcoming"
    if due == reference:
        event = "due_today"            # the email says a date, and that date is the day it arrived
    elif due < reference:
        if not dates.has_overdue_cue(quote.evidence):
            return "out_of_range"
        event = "overdue"
    elif due > reference + timedelta(days=quote.cfg.deadline_max_horizon_days):
        return "out_of_range"
    return _Reading(event, due, assumption, alt_date)


def _read_overdue(quote: _Quote, stated: date | None) -> "_Reading | str":
    evidence, reference = quote.evidence, quote.reference
    if not dates.has_overdue_cue(evidence):
        return "event_not_in_quote"
    if not isinstance(stated, date):
        return _Reading("overdue", reference)
    # The date must be in the quote, or written plainly elsewhere in the email ("Due date: ...").
    if stated not in dates.find_dates(evidence, reference).dates and stated not in dates.find_dates(quote.content, reference).dates:
        return _Reading("overdue", reference)     # a date the email does not contain is not trusted
    if stated > reference:
        return "overdue_in_future"
    if (reference - stated).days > quote.cfg.overdue_max_days:
        return "too_stale"
    return _Reading("overdue", stated)


def _read_event(event: str, quote: _Quote, stated: date | None) -> "_Reading | str":
    """The event and due date the quote supports for the event the model named."""
    evidence, reference = quote.evidence, quote.reference
    if event == "upcoming":
        return _read_upcoming(quote, stated)
    if event == "due_today":
        if not (dates.has_today_cue(evidence) or reference in dates.find_dates(evidence, reference).dates):
            return "event_not_in_quote"
        return _Reading("due_today", reference)
    if event == "overdue":
        return _read_overdue(quote, stated)
    # payment_failed
    if not dates.has_failed_cue(evidence):
        return "event_not_in_quote"
    return _Reading(event, reference)


def _act_now_refusal(raw: _Deadline, reading: _Reading, quote: _Quote) -> str | None:
    """Overdue / failed-payment events must be payments, and without a date of their own need
    evidence that action is wanted now."""
    event = reading.event
    if event in ("overdue", "payment_failed") and raw.kind != "payment":
        return "not_payment"
    if event in ("overdue", "payment_failed") and reading.due == quote.reference:
        # An act-now event with no date of its own needs evidence that action is wanted NOW:
        # a stated amount, and either strong overdue wording in the quote (not just "outstanding") or
        # a request / consequence anywhere in the email. A balance merely shown is not an alarm.
        if not _clip(raw.amount, 64):
            return "no_due_evidence"
        if event == "overdue" and not (dates.has_strong_overdue_cue(quote.evidence) or dates.has_action_cue(quote.content)):
            return "no_due_evidence"
    return None


def _amount_and_account(raw: _Deadline, content: str) -> "tuple[str | None, str | None] | str":
    """The amount and account reference, each only if the email really contains it."""
    amount = _clip(raw.amount, 64)
    if amount:
        amount_norm = fingerprint.normalize_amount(amount)
        if amount_norm is None or not _amount_in(content, amount_norm):
            return "amount_not_in_email"
        if amount_norm.split()[-1] == "0.00":
            return "zero_amount"
    account_ref = _clip(raw.account_ref, 64)
    if account_ref:
        account_norm = fingerprint.normalize_account_ref(account_ref)
        if account_norm is None or not _account_in(content, account_norm):
            return "account_not_in_email"
    return amount, account_ref


def validate(  # noqa: PLR0913 - public entry point; tests and intake call it positionally
    raw: _Deadline, content: str, received: datetime, cfg: NudgesConfig, tz_name: str | None = None,
    sender: str = "", user_convention: str | None = None,
) -> "Extraction | str":
    """An Extraction, or the reason it was rejected. `content` is the email as the gates
    left it (quoted history already removed). "Today" is the day the email arrived in the
    user's own time zone when `tz_name` is given (an 8 PM Pacific email is already the next day in UTC)."""
    refusal = _evidence_refusal(raw, content)
    if refusal:
        return refusal
    evidence = raw.evidence.strip()
    reference = to_local(received, tz_name).date() if tz_name else received.date()
    stated = _parse_due(raw.due_date)
    if isinstance(stated, str):           # "bad_date"
        return "bad_date"
    quote = _Quote(evidence, content, reference, cfg, sender, user_convention)

    reading = _read_event(raw.event, quote, stated)
    if isinstance(reading, str):
        return reading
    refusal = _act_now_refusal(raw, reading, quote)
    if refusal:
        return refusal
    found = _amount_and_account(raw, content)
    if isinstance(found, str):
        return found
    amount, account_ref = found

    confidence = raw.confidence.lower()
    kind = KIND_FOR_EVENT.get(reading.event) or ("payment" if raw.kind == "payment" else "other")
    return Extraction(
        event=reading.event, kind=kind, amount=amount, account_ref=account_ref,
        due_date=reading.due, evidence=evidence, confidence=confidence if confidence in ("high", "medium", "low") else "low",
        already_handled=raw.already_handled, date_assumption=reading.assumption, alt_date=reading.alt_date,
    )


def _clip(value: object, limit: int) -> str | None:
    text = re.sub(r"\s+", " ", str(value)).strip() if value not in (None, "") else ""
    return text[:limit] or None
