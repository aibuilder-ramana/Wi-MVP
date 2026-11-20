"""Finding a promise in an email the user SENT: a free cue prefilter, ONE bounded
model call, and validation in code. The model reads; code decides.

The model returns words - a sentence copied from the email and the words that
give the deadline. It does not supply the date that is used, the title, or the
recipient's name. Every check below must pass, and the first failure is the
recorded reason. A model error, timeout or malformed reply is a retried
failure (ExtractionError), never "no commitment".
"""
import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import List, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from llm_gateway.usage import Feature, LLMUsage

from ..config import NudgesConfig
from ..deadlines.detect import ExtractionError, LlmComplete
from . import people, when

logger = logging.getLogger("wi_nudges.commitments.detect")

EXTRACTOR_VERSION = "cm1"
MAX_EVIDENCE = 300
MAX_PROMPT_CHARS = 6000
HEADER_CHARS = 600
WINDOW_CHARS = 500
PROXIMITY_CHARS = 120

_SYSTEM = """You read ONE email that the USER SENT. Find promises the sender (the user) made to the recipient to do something by a specific time. Reply with ONLY a JSON object, nothing else:
{"commitments": []}
or
{"commitments": [{"promiser": "me" or "other" or "unclear", "is_request": true or false, "is_conditional": true or false, "is_hedged": true or false, "already_done": true or false, "evidence": "<ONE sentence copied EXACTLY, word for word, from the email, containing the promise and its timing>", "due_expression": "<the words that give the deadline, copied EXACTLY from the evidence, e.g. by Friday>", "due_date_guess": "YYYY-MM-DD" or null, "recipient_hint": "<the name the sender uses for the person, as written>" or null, "confidence": "high" or "medium" or "low"}]}

Rules:
- Only a FIRST-PERSON promise by the sender counts: "I'll send the draft by Friday", "let me check and get back to you tomorrow". Not a request ("can you send me the file by Friday?"), not something the other person will do, not "we'll", and nothing quoted from or forwarded from another message.
- promiser is "me" only when the sender personally promises it. is_request is true when the sender is asking someone else to do it.
- is_hedged is true for "I'll try", "I hope to", "I might", "maybe", "probably". is_conditional is true for "if", "once", "unless". already_done is true when the email says it was already done.
- If there is no stated time ("I'll send it", "soon", "when I get a chance"), there is no commitment: return {"commitments": []}.
- evidence and due_expression must be copied character for character. Do not rewrite, shorten or combine them.
- due_date_guess is your own reading of the date, used only as a cross-check; use null if unsure.
- confidence is "high" only for a plain, firm, personal promise with a clear time.
- Newsletters, marketing and automated messages: {"commitments": []}.
- List only promises by the sender."""

# ---------------------------------------------------------------- prefilter

_FIRST_PERSON = re.compile(
    r"\b(?:i'll|i will|i am going to|i'm going to|let me|i can (?:send|get|have|do)|i'll make sure|i will make sure|i promise)\b", re.I)
_TIME_WORD = (
    r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:day)?\b|tomorrow|today|tonight|eod|cob|end of (?:the )?(?:day|week|month)"
    r"|next\b|by\b|this week|in (?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|a few|a couple of) (?:days?|weeks?)"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.? \d{1,2}|\d{1,2}/\d{1,2}|\d{1,2}(?:st|nd|rd|th)\b|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*"
)
_TIME_CUE = re.compile(r"\b(?:" + _TIME_WORD + r")", re.I)
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")
_HEDGE = re.compile(r"\b(?:try(?:ing)? to|hope to|hoping to|might|maybe|perhaps|probably|possibly|if|unless|once|assuming|provided)\b", re.I)


def _unwrap(text: str) -> str:
    """Plain-text mail is hard-wrapped at about 78 characters, so a single line break is not the end of a
    sentence; a blank line (a paragraph break) is."""
    return re.sub(r"(?<!\n)\n(?!\n)", " ", text)


def normalize_quotes(text: str) -> str:
    return (text or "").replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')


def has_first_person_cue(text: str) -> bool:
    return bool(_FIRST_PERSON.search(normalize_quotes(text)))


def cue_positions(text: str) -> list[int]:
    return [m.start() for m in _FIRST_PERSON.finditer(normalize_quotes(text))]


def looks_like_commitment(authored: str) -> bool:
    """A first-person promise cue AND a time cue in the same sentence, within about 120
    characters of each other. A date elsewhere in the email does not count."""
    for sentence in _SENTENCE.finditer(_unwrap(normalize_quotes(authored))):
        s = sentence.group(0)
        for cue in _FIRST_PERSON.finditer(s):
            for t in _TIME_CUE.finditer(s):
                if abs(t.start() - cue.end()) <= PROXIMITY_CHARS or abs(cue.start() - t.end()) <= PROXIMITY_CHARS:
                    return True
    return False


def excerpt(headers_text: str, authored: str, limit: int = MAX_PROMPT_CHARS) -> str:
    """What the model is shown: the header, then what the user wrote (a forwarded block is
    never shown). A long email gets windows around the promise cues."""
    header = headers_text[:HEADER_CHARS]
    body = authored.strip()
    budget = limit - len(header) - 2
    if len(body) <= budget:
        return header + "\n\n" + body
    spans: list[tuple[int, int]] = []
    for pos in cue_positions(body):
        a, b = max(pos - WINDOW_CHARS, 0), min(pos + WINDOW_CHARS, len(body))
        if spans and a <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], b))
        else:
            spans.append((a, b))
    pieces: list[str] = []
    used = 0
    for a, b in spans:
        if used + (b - a) + 8 > budget:
            break
        pieces.append(body[a:b])
        used += (b - a) + 8
    return header + "\n\n" + ("\n[...]\n".join(pieces) if pieces else body[:budget])


def user_prompt(headers_text: str, authored: str, sent: date, tz_name: str) -> str:
    return (
        f"Email sent: {sent.isoformat()} ({sent:%A}), time zone {tz_name}.\n\n{excerpt(headers_text, authored)}"
    )


# ------------------------------------------------------------------- model

class _Commitment(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    promiser: str
    is_request: StrictBool
    is_conditional: StrictBool
    is_hedged: StrictBool
    already_done: StrictBool
    evidence: str
    due_expression: str
    due_date_guess: str | None = None
    recipient_hint: str | None = None
    confidence: str


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    commitments: list[_Commitment]


def parse_answer(raw: str) -> list[_Commitment]:
    text = (raw or "").strip()
    try:
        data = json.loads(text)
    except ValueError:
        match = re.search(r"\{.*\}", text, re.DOTALL)         # wrapped in prose or a code fence
        try:
            data = json.loads(match.group(0)) if match else None
        except ValueError:
            data = None
    if not isinstance(data, dict):
        raise ExtractionError("malformed", "reply is not a JSON object")
    try:
        return _Answer.model_validate(data).commitments
    except ValidationError as error:
        raise ExtractionError("malformed", "reply does not fit the schema") from error


async def extract(  # noqa: PLR0913 - model-call entry point intake and tests call positionally
    headers_text: str, authored: str, sent: date, tz_name: str, llm_complete: LlmComplete, cfg: NudgesConfig,
    *, user_id: uuid.UUID,
) -> list[_Commitment]:
    """The model's schema-checked list (possibly empty). Raises ExtractionError for a timeout,
    a failed call, or a reply that is not the JSON we asked for."""
    try:
        raw = await asyncio.wait_for(
            llm_complete(
                _SYSTEM, user_prompt(headers_text, authored, sent, tz_name), LLMUsage(Feature.NUDGES_COMMITMENTS, user_id),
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


# -------------------------------------------------------------- validation

@dataclass(frozen=True)
class Accepted:
    evidence: str
    due_expression: str
    resolved: when.Resolved
    recipient_hint: str | None
    confidence: str


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_quotes(text) or "").strip().casefold()


def _pick_item(items: list[_Commitment]) -> _Commitment | str:
    """The single item to check, or why there is none."""
    mine = [c for c in items if c.promiser == "me" and not c.is_request]
    if len(mine) > 1:
        return "multiple_commitments"          # never silently picks one
    if not items:
        return "no_commitment"
    return mine[0] if mine else items[0]


def _flag_refusal(item: _Commitment) -> str | None:
    """The model's own flags that rule the item out."""
    if item.promiser != "me":
        return "not_my_promise"
    if item.is_request:
        return "request"
    if item.is_conditional:
        return "conditional"
    if item.is_hedged:
        return "hedged"
    if item.already_done:
        return "already_done"
    if item.confidence.lower() != "high":
        return "low_confidence"
    return None


def _evidence_refusal(evidence: str, headers: dict[str, str], body: str, authored: str) -> str | None:
    """The quote must be the user's own firm, first-person words."""
    if not evidence or len(evidence) > MAX_EVIDENCE:
        return "bad_evidence"
    if _norm(evidence) not in _norm(authored):
        # Not in what the user wrote. If it is somewhere else in the message it was forwarded text.
        return "in_forwarded_text" if _norm(evidence) in _norm(body) else "evidence_not_found"
    if people.is_quoted_line(authored, evidence):
        return "quoted_line"
    if people.is_auto_reply(headers, authored):
        return "auto_reply"
    if not has_first_person_cue(evidence):
        return "no_first_person"
    if _HEDGE.search(normalize_quotes(evidence)):
        # The model said it was firm, the words say otherwise ("I'll try", "if", "once", "might").
        return "hedged" if re.search(r"\b(?:try|hope|hoping|might|maybe|perhaps|probably|possibly)\b", evidence, re.I) else "conditional"
    return None


def _date_refusal(item: _Commitment, resolved: when.Resolved, sent: date, cfg: NudgesConfig) -> str | None:
    """The resolved date must agree with the model's own guess and fall in the horizon."""
    if item.due_date_guess and not resolved.phrase:
        # A second, independent reading must agree on a concrete date. A period phrase ("this week") has no
        # single right answer - the model reads it as the weekend, we use Friday - and the question states
        # the assumption in words, so the user sees exactly what was assumed.
        try:
            guess = date.fromisoformat(item.due_date_guess)
        except ValueError:
            return "date_disagreement"
        if guess != resolved.due:
            return "date_disagreement"
    if resolved.due < sent or resolved.due > sent + timedelta(days=cfg.commitment_horizon_days):
        return "out_of_range"
    return None


def validate(  # noqa: PLR0913 - entry point intake and tests call positionally
    items: list[_Commitment], headers: dict[str, str], body: str, authored: str, sent: date, cfg: NudgesConfig,
) -> Accepted | str:
    """An Accepted promise, or the reason it was dropped (the funnel outcome name)."""
    item = _pick_item(items)
    if isinstance(item, str):
        return item
    evidence = item.evidence.strip()
    refusal = _flag_refusal(item) or _evidence_refusal(evidence, headers, body, authored)
    if refusal:
        return refusal
    expression = item.due_expression.strip()
    if not expression or _norm(expression) not in _norm(evidence):
        return "bad_due_expression"

    resolved = when.resolve(expression, sent)
    if isinstance(resolved, str):
        return resolved
    refusal = _date_refusal(item, resolved, sent, cfg)
    if refusal:
        return refusal
    return Accepted(evidence, expression, resolved, (item.recipient_hint or "").strip() or None, item.confidence.lower())


# ------------------------------------------------------------- sensitivity

_MONEY = re.compile(
    r"[$€£₹]|\b(?:invoice|invoices|payment|payments|payroll|bank|banking|tax|taxes|salary|wire transfer|refund|loan|mortgage"
    r"|credit card|billing|usd|eur|gbp|inr)\b", re.I)
_HEALTH = re.compile(
    r"\b(?:doctor|dr\.|clinic|prescription|diagnosis|diagnos\w+|therapy|therapist|lab results?|insurance claim|medical|hospital"
    r"|surgery|physician|medication|dentist)\b", re.I)


def looks_sensitive(*texts: str | None) -> bool:
    """Money or health wording in the quote or subject: shown generically on the lock screen (spec 5.4)."""
    joined = " ".join(t for t in texts if t)
    return bool(_MONEY.search(joined) or _HEALTH.search(joined))
