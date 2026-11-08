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
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Awaitable, Callable, List, Optional

from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from ..config import NudgesConfig
from . import dates, fingerprint

logger = logging.getLogger("wi_nudges.deadlines.detect")

EXTRACTOR_VERSION = "dl2"
MAX_EVIDENCE = 300
MAX_PROMPT_CHARS = 6000
HEADER_CHARS = 600
WINDOW_CHARS = 400
JSON_MODE = {"type": "json_object"}

LlmComplete = Callable[[str, str], Awaitable[str]]

_SYSTEM = """You read one email and find the single most important upcoming deadline the RECIPIENT must act on: a payment due, a renewal, a form or document due. Reply with ONLY a JSON object, nothing else:
{"deadline": null}
or
{"deadline": {"kind": "payment" or "other", "amount": "<amount as written in the email, e.g. $84.20>" or null, "account_ref": "<account or card reference as written in the email, e.g. ending 4417>" or null, "due_date": "YYYY-MM-DD", "evidence": "<ONE sentence copied EXACTLY, word for word, from the email, that states the due date>", "confidence": "high" or "medium" or "low", "already_handled": true or false}}

Rules:
- Use the earliest upcoming deadline. If there is no explicit calendar date, return {"deadline": null}. NEVER turn "in 5 days", "tomorrow" or "next week" into a date.
- "evidence" must be copied character for character from the email and must contain the due date as the email writes it.
- "amount" and "account_ref" must appear in the email exactly as you give them; use null when the email does not state them. Never guess or infer them.
- already_handled is true when the email says it is paid, received, thank you for your payment, or that autopay / automatic payment will take care of it, or when nothing is asked of the recipient.
- Marketing, newsletters, receipts, order confirmations, shipping notices and chat are {"deadline": null}.
- confidence is "high" only when the email plainly asks the recipient to do something by that date.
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

    kind: str
    amount: Optional[str] = None
    account_ref: Optional[str] = None
    due_date: str
    evidence: str
    confidence: str
    already_handled: StrictBool


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    deadline: Optional[_Deadline]


@dataclass
class Extraction:
    kind: str
    amount: Optional[str]
    account_ref: Optional[str]
    due_date: date
    evidence: str
    confidence: str
    already_handled: bool


def looks_like_deadline(text: str, reference: date) -> bool:
    """The free prefilter: a deadline word AND something that reads as a date.
    Most mail (newsletters, chat, receipts) stops here with no model call, which
    is also what keeps email that is not about a deadline from being sent to the model."""
    if not dates.has_deadline_cue(text):
        return False
    found = dates.find_dates(text, reference)
    return bool(found.dates) or found.ambiguous


def excerpt(content: str, limit: int = MAX_PROMPT_CHARS) -> str:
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
    spans = dates.date_spans(body)
    if not spans:
        return header + "\n\n" + body[:limit - len(header) - 2]
    ranked = sorted(spans, key=lambda s: (not any(abs(c - s[0]) <= 200 for c in cues), s[0]))
    budget = limit - len(header) - 2
    chosen: List[tuple] = []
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
        f"{excerpt(content)}"
    )


async def extract(
    content: str, received: datetime, today: date, tz_name: str, llm_complete: LlmComplete, cfg: NudgesConfig,
) -> Optional[_Deadline]:
    """The model's checked-for-shape answer: a `_Deadline`, or None for an
    explicit {"deadline": null}. Raises ExtractionError for a timeout, a
    failed call, or a reply that is not the JSON we asked for."""
    try:
        raw = await asyncio.wait_for(
            llm_complete(_SYSTEM, build_user_prompt(content, received, today, tz_name)),
            timeout=cfg.deadline_extractor_timeout_seconds,
        )
    except asyncio.TimeoutError as error:
        raise ExtractionError("timeout", f"no answer within {cfg.deadline_extractor_timeout_seconds:g}s") from error
    except ExtractionError:
        raise
    except Exception as error:
        raise ExtractionError("provider", type(error).__name__) from error
    return parse_answer(raw)


def parse_answer(raw: str) -> Optional[_Deadline]:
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


def validate(raw: _Deadline, content: str, received: datetime, cfg: NudgesConfig) -> "Extraction | str":
    """An Extraction, or the reason it was rejected."""
    try:
        due = date.fromisoformat(raw.due_date)
    except ValueError:
        return "bad_date"
    evidence = raw.evidence.strip()
    if not evidence or len(evidence) > MAX_EVIDENCE:
        return "bad_evidence"
    if _norm(evidence) not in _norm(content):
        return "evidence_not_found"
    reference = received.date()
    if not dates.quote_supports(evidence, due, reference):
        return "ambiguous_date" if dates.find_dates(evidence, reference).ambiguous else "date_not_in_quote"
    if due < reference - timedelta(days=1) or due > reference + timedelta(days=cfg.deadline_max_horizon_days):
        return "out_of_range"

    amount = _clip(raw.amount, 64)
    if amount:
        amount_norm = fingerprint.normalize_amount(amount)
        if amount_norm is None or not _amount_in(content, amount_norm):
            return "amount_not_in_email"
    account_ref = _clip(raw.account_ref, 64)
    if account_ref:
        account_norm = fingerprint.normalize_account_ref(account_ref)
        if account_norm is None or not _account_in(content, account_norm):
            return "account_not_in_email"
    confidence = raw.confidence.lower()
    return Extraction(
        kind="payment" if raw.kind == "payment" else "other", amount=amount, account_ref=account_ref,
        due_date=due, evidence=evidence, confidence=confidence if confidence in ("high", "medium", "low") else "low",
        already_handled=raw.already_handled,
    )


def _clip(value, limit: int) -> Optional[str]:
    text = re.sub(r"\s+", " ", str(value)).strip() if value not in (None, "") else ""
    return text[:limit] or None
