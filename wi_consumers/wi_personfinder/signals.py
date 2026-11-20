"""Retrieve PersonFinder v1 candidates from real Postgres interaction rows.

There is no Google Contacts model in this repository today.  A v1 "contact"
therefore means a non-self participant actually observed in the user's synced
Gmail or Calendar data.  This module deliberately does not touch Graphiti or
the synthetic/demo Expertise tables.

2026-10-31: gmail_messages/gmail_threads/calendar_events were dropped (their
content now travels only inside the ingestion event - see wi_connectors/
persistence.py's module docstring) and this module's direct SQL join against
them went with them. retrieve_candidate_signals below now returns no
candidates - a known, accepted regression, not a bug - until this is rebuilt
against wi_consumers/wi_personfinder/ingestion_consumer.py's event-log consumer instead
(see that module's _handle, currently also a stub). Kept importable and
callable with its original signature/return shape so wi_super_root doesn't
need to change anything at its call site when that happens.
"""

from __future__ import annotations

import math
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select

from wi_common.db.models import GoogleConnection
from wi_common.db.session import db_manager

_MAX_CANDIDATES = 30
_MAX_EVIDENCE_PER_CANDIDATE = 5

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9.+_-]*")
_STOP_WORDS = {
    "a",
    "about",
    "advice",
    "an",
    "and",
    "any",
    "at",
    "be",
    "can",
    "could",
    "do",
    "find",
    "for",
    "from",
    "help",
    "i",
    "in",
    "is",
    "know",
    "me",
    "my",
    "of",
    "on",
    "or",
    "people",
    "person",
    "please",
    "someone",
    "talk",
    "that",
    "the",
    "them",
    "to",
    "we",
    "who",
    "with",
    "would",
}


@dataclass(frozen=True)
class EvidenceSignal:
    source_type: Literal["gmail", "calendar"]
    reference_id: str
    observed_at: datetime | None
    summary: str
    searchable_text: str


@dataclass
class CandidateSignals:
    candidate_id: str
    display_name: str
    email: str
    interaction_count: int = 0
    last_interaction: datetime | None = None
    topical_hit_count: int = 0
    signal_score: float = 0.0
    evidence: list[EvidenceSignal] = field(default_factory=list)

    @property
    def frequency(self) -> Literal["low", "medium", "high"]:
        return frequency_label(self.interaction_count)


def _flatten_context(value: Any) -> Iterable[str]:
    if value is None:
        return
    if isinstance(value, dict):
        for nested in value.values():
            yield from _flatten_context(nested)
    elif isinstance(value, (list, tuple, set)):
        for nested in value:
            yield from _flatten_context(nested)
    elif isinstance(value, (str, int, float, bool)):
        yield str(value)


def request_keywords(
    request: str, conversation_context: dict[str, Any] | None = None
) -> set[str]:
    context = " ".join(_flatten_context(conversation_context or {}))
    tokens = _TOKEN_RE.findall(f"{request} {context}".lower())
    return {
        token
        for token in tokens
        if len(token) >= 3 and token not in _STOP_WORDS and not token.isdigit()
    }


def _stem(token: str) -> str:
    for suffix in ("ing", "ers", "ies", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)].rstrip("e")
    return token.rstrip("e")


def text_matches_keywords(text: str, keywords: set[str]) -> bool:
    if not keywords:
        return False
    haystack = text.lower()
    haystack_tokens = {_stem(token) for token in _TOKEN_RE.findall(haystack)}
    return any(
        keyword in haystack or _stem(keyword) in haystack_tokens for keyword in keywords
    )


def frequency_label(count: int) -> Literal["low", "medium", "high"]:
    if count >= 8:
        return "high"
    if count >= 3:
        return "medium"
    return "low"


def _recency_score(when: datetime | None, now: datetime) -> float:
    if when is None:
        return 0.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    days = max(0, (now - when).days)
    if days <= 30:
        return 1.0
    if days <= 90:
        return 0.75
    if days <= 180:
        return 0.5
    if days <= 365:
        return 0.25
    return 0.1


def calculate_signal_score(
    candidate: CandidateSignals, has_keywords: bool, now: datetime
) -> float:
    topic = min(candidate.topical_hit_count / 3.0, 1.0) if has_keywords else 0.5
    frequency = min(math.log1p(candidate.interaction_count) / math.log1p(20), 1.0)
    recency = _recency_score(candidate.last_interaction, now)
    return round((0.55 * topic) + (0.25 * frequency) + (0.20 * recency), 4)


def _normalise_email(value: Any) -> str:
    return str(value or "").strip().lower()


def _looks_like_person_email(email: str) -> bool:
    local_part = (
        email.partition("@")[0].replace("-", "").replace("_", "").replace(".", "")
    )
    return not any(
        marker in local_part for marker in ("noreply", "donotreply", "mailerdaemon")
    )


def _display_name(name: Any, email: str) -> str:
    cleaned = str(name or "").strip().strip('"')
    return cleaned or email


def _aware(when: datetime | None) -> datetime | None:
    if when is not None and when.tzinfo is None:
        return when.replace(tzinfo=UTC)
    return when


def _evidence_sort_key(
    evidence: EvidenceSignal, keywords: set[str]
) -> tuple[int, float]:
    matched = 1 if text_matches_keywords(evidence.searchable_text, keywords) else 0
    when = evidence.observed_at
    if when is None:
        timestamp = 0.0
    else:
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        timestamp = when.timestamp()
    return matched, timestamp


@dataclass(frozen=True)
class _Matching:
    """What every interaction is scored against: the request's keywords and
    the user's own addresses (never a candidate)."""
    keywords: set[str]
    own_emails: set[str]


def _add_interaction(  # noqa: PLR0913 - keyword-only; tests call it by these names
    candidates: dict[str, CandidateSignals],
    *,
    email: str,
    name: Any,
    evidence: EvidenceSignal,
    keywords: set[str],
    own_emails: set[str],
) -> None:
    email = _normalise_email(email)
    if not email or email in own_emails or not _looks_like_person_email(email):
        return
    candidate = candidates.get(email)
    if candidate is None:
        candidate = CandidateSignals(
            candidate_id=email,
            display_name=_display_name(name, email),
            email=email,
        )
        candidates[email] = candidate
    elif candidate.display_name == candidate.email and name:
        candidate.display_name = _display_name(name, email)

    candidate.interaction_count += 1
    observed_at = _aware(evidence.observed_at)
    candidate.last_interaction = _aware(candidate.last_interaction)
    if observed_at is not None and (
        candidate.last_interaction is None or observed_at > candidate.last_interaction
    ):
        candidate.last_interaction = observed_at
    if text_matches_keywords(
        f"{candidate.display_name} {email} {evidence.searchable_text}", keywords
    ):
        candidate.topical_hit_count += 1
    if all(
        existing.reference_id != evidence.reference_id
        for existing in candidate.evidence
    ):
        candidate.evidence.append(evidence)


def _gmail_interaction(message: Any, thread: Any) -> tuple[EvidenceSignal, dict[str, str | None]]:
    """One Gmail message as evidence, and its participants {email: name or None}.

    message/thread are the (message, thread) ORM row pairs retrieve_candidate_signals
    used to read; those models are gone (see the module docstring), so Any."""
    subject = message.subject or thread.subject or "(no subject)"
    snippet = thread.snippet or ""
    evidence = EvidenceSignal(
        source_type="gmail",
        # The snippet/search text below belongs to the Gmail thread,
        # not necessarily this individual message. Point provenance
        # at that exact source object instead of pretending a
        # message-level id supports thread-level text.
        reference_id=thread.google_thread_id,
        observed_at=message.internal_date,
        summary=f"Email subject: {subject}",
        searchable_text=f"{subject} {snippet}",
    )
    participants: dict[str, str | None] = {
        _normalise_email(participant_email): None
        for participant_email in [
            *(message.recipients or []),
            *(message.cc or []),
            *(message.bcc or []),
        ]
        if _normalise_email(participant_email)
    }
    sender_email = _normalise_email(message.sender_email)
    if sender_email:
        participants[sender_email] = message.sender_name
    return evidence, participants


def _calendar_interaction(event: Any) -> tuple[EvidenceSignal, dict[str, str | None]]:
    """One calendar event as evidence, and its participants {email: name or None}."""
    evidence = EvidenceSignal(
        source_type="calendar",
        reference_id=event.google_event_id,
        observed_at=event.start_time,
        summary=f"Calendar event: {event.title or '(untitled event)'}",
        searchable_text=f"{event.title or ''} {event.location or ''}",
    )
    participants: dict[str, str | None] = {}
    organizer_email = _normalise_email(event.organizer_email)
    if organizer_email:
        participants[organizer_email] = None
    for attendee in event.attendees or []:
        if not isinstance(attendee, dict):
            continue
        attendee_email = _normalise_email(attendee.get("email"))
        if attendee_email:
            participants[attendee_email] = attendee.get("name") or participants.get(
                attendee_email
            )
    return evidence, participants


def _add_all(
    candidates: dict[str, CandidateSignals], evidence: EvidenceSignal, participants: dict[str, str | None], matching: _Matching,
) -> None:
    for participant_email, participant_name in participants.items():
        _add_interaction(
            candidates, email=participant_email, name=participant_name, evidence=evidence,
            keywords=matching.keywords, own_emails=matching.own_emails,
        )


async def retrieve_candidate_signals(
    user_id: uuid.UUID,
    request: str,
    conversation_context: dict[str, Any] | None = None,
) -> list[CandidateSignals]:
    """Return a bounded best-first candidate list, fully tenant-scoped."""
    keywords = request_keywords(request, conversation_context)
    now = datetime.now(UTC)
    candidates: dict[str, CandidateSignals] = {}

    async with db_manager.session() as session:
        connection_rows = (
            await session.execute(
                select(GoogleConnection.id, GoogleConnection.google_email).where(
                    GoogleConnection.user_id == user_id,
                )
            )
        ).all()
        connection_ids = [row.id for row in connection_rows]
        own_emails = {_normalise_email(row.google_email) for row in connection_rows}

    # No source of interaction rows any more - see this module's
    # docstring. connection_ids/own_emails above are kept (still cheap,
    # still correct) so the real fix only has to add data back in, not
    # also re-derive this part.
    # (message, thread) ORM row pairs and calendar event rows once there
    # are interaction tables again; those models are gone, so nothing to
    # name yet.
    gmail_rows: list[tuple[Any, Any]] = []
    calendar_rows: list[Any] = []

    matching = _Matching(keywords, own_emails)
    for message, thread in gmail_rows:
        _add_all(candidates, *_gmail_interaction(message, thread), matching)
    for event in calendar_rows:
        _add_all(candidates, *_calendar_interaction(event), matching)

    for candidate in candidates.values():
        candidate.evidence.sort(
            key=lambda item: _evidence_sort_key(item, keywords), reverse=True
        )
        candidate.evidence = candidate.evidence[:_MAX_EVIDENCE_PER_CANDIDATE]
        candidate.signal_score = calculate_signal_score(candidate, bool(keywords), now)

    return sorted(
        candidates.values(),
        key=lambda item: (
            item.topical_hit_count,
            item.signal_score,
            _aware(item.last_interaction) or datetime.min.replace(tzinfo=UTC),
        ),
        reverse=True,
    )[:_MAX_CANDIDATES]
