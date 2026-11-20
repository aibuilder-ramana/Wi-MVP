"""Builders for the deadline-suggestion tests: an ingested email, a canned
model answer, and a fake model that records what it was asked."""
import json
import uuid
from datetime import timedelta
from types import SimpleNamespace
from typing import List, Optional

from sqlalchemy import select

from wi_common.db.models import (
    ConnectorSyncState,
    DeadlineSuggestion,
    GoogleConnection,
    GoogleConnectionStatus,
    IngestionDocument,
    PendingActionStatus,
    PendingAgentAction,
)

from .helpers import NOW

BODY = "Your payment of $84.20 is due by November 14, 2026. Pay online to avoid a late fee."
EVIDENCE = "Your payment of $84.20 is due by November 14, 2026"
SENDER = "Acme Electric <billing@acme-electric.com>"


def email_text(subject="Your November bill is ready", sender=SENDER, body=BODY) -> str:
    return f"Subject: {subject}\nFrom: {sender}\nTo: me@example.com\n\n{body}"


def bill(amount="$84.20", account=None, due="November 14, 2026", sender=SENDER):
    """(email content, matching model answer) for a bill - the email really
    contains the amount, account and quote the answer cites, as grounding requires."""
    sentence = f"Your payment of {amount} is due by {due}"
    body = f"{sentence}." + (f" Card {account}." if account else "") + " Pay online to avoid a late fee."
    return email_text(sender=sender, body=body), deadline_json(
        amount=amount, account_ref=account, evidence=sentence, due_date=_iso(due),
    )


def _iso(due: str) -> str:
    from datetime import datetime as _dt
    return _dt.strptime(due, "%B %d, %Y").date().isoformat()


def deadline_json(**over) -> str:
    deadline = {
        "kind": "payment", "amount": "$84.20", "account_ref": None,
        "due_date": "2026-11-14", "evidence": EVIDENCE, "confidence": "high", "already_handled": False,
    }
    deadline.update(over)
    return json.dumps({"deadline": deadline})


NO_DEADLINE = json.dumps({"deadline": None})


class FakeLlm:
    """Async stand-in for the extractor model. Answers from a queue, then
    `default`; an Exception in the queue is raised."""

    def __init__(self, *answers, default: str | None = None):
        self.answers = list(answers)
        self.default = default if default is not None else deadline_json()
        self.calls: list[tuple] = []
        self.usages: list = []  # the LLMUsage each call was attributed to

    async def __call__(self, system: str, user: str, usage) -> str:
        self.calls.append((system, user))
        self.usages.append(usage)
        answer = self.answers.pop(0) if self.answers else self.default
        if isinstance(answer, BaseException):
            raise answer
        return answer


async def add_email(
    db, user_id, *, content: str | None = None, sender: str = SENDER, labels=("INBOX",), thread_id: str = "thread-1",
    received=None, source_id: uuid.UUID | None = None, source_type: str = "GMAIL_MESSAGE",
    doc_user_id: uuid.UUID | None = None, doc_hash: str | None = None,
    discovery_started_at=None, watch_registered: bool = True, connected_at=None,
):
    """Stores the IngestionDocument row and returns the event the consumer
    would hand the handler (plus the content the consumer would have read
    from S3, as `.content`)."""
    source_id = source_id or uuid.uuid4()
    content_hash = uuid.uuid4().hex
    received = received or NOW - timedelta(hours=2)
    async with db.session() as session:
        connection = (await session.execute(select(GoogleConnection).where(
            GoogleConnection.user_id == user_id,
            GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
        ))).scalars().first()
        if connection is None:
            connection = GoogleConnection(
                user_id=user_id, google_subject_id=f"subject-{user_id}", google_email="me@example.com",
                encrypted_refresh_token="test", granted_scopes=["https://www.googleapis.com/auth/gmail.readonly"],
                status=GoogleConnectionStatus.ACTIVE, connected_at=connected_at or received - timedelta(days=1),
            )
            session.add(connection)
            await session.flush()
        stream = (await session.execute(select(ConnectorSyncState).where(
            ConnectorSyncState.connection_id == connection.id,
            ConnectorSyncState.connector_type == "gmail",
            ConnectorSyncState.resource_key == "",
        ))).scalar_one_or_none()
        if watch_registered:
            started = discovery_started_at or received - timedelta(minutes=1)
            if stream is None:
                session.add(ConnectorSyncState(
                    connection_id=connection.id, connector_type="gmail", resource_key="",
                    extra={"nudges_discovery_started_at": started.isoformat()},
                ))
            elif discovery_started_at is not None:
                stream.extra = {**(stream.extra or {}), "nudges_discovery_started_at": started.isoformat()}
        session.add(IngestionDocument(
            id=uuid.uuid4(), user_id=doc_user_id or user_id, source_type=source_type, source_id=source_id,
            content_hash=doc_hash or content_hash,
            doc_metadata={
                "message_id": str(source_id), "thread_id": thread_id, "sender": sender, "labels": list(labels),
                "internal_date": received.isoformat(), "recipients": "me@example.com",
                "connection_id": str(connection.id),
            },
        ))
    return SimpleNamespace(
        id=1, user_id=user_id, source_type=source_type, source_id=source_id, content_hash=content_hash,
        content=content if content is not None else email_text(sender=sender),
    )


async def rows(db, user_id=None) -> list[DeadlineSuggestion]:
    from sqlalchemy import select

    async with db.session() as session:
        stmt = select(DeadlineSuggestion).order_by(DeadlineSuggestion.created_at, DeadlineSuggestion.id)
        if user_id is not None:
            stmt = stmt.where(DeadlineSuggestion.user_id == user_id)
        return list((await session.execute(stmt)).scalars().all())


async def only_row(db, user_id=None) -> DeadlineSuggestion:
    found = await rows(db, user_id)
    assert len(found) == 1, f"expected 1 suggestion row, got {len(found)}"
    return found[0]


async def update_row(db, suggestion_id, **fields) -> None:
    async with db.session() as session:
        row = await session.get(DeadlineSuggestion, suggestion_id)
        for key, value in fields.items():
            setattr(row, key, value)
        if fields.get("status") in ("DECLINED", "ACCEPTED", "EXPIRED", "SUPPRESSED") and row.pending_action_id is not None:
            # A real answer closes the pending action with the suggestion; a live one would hold every later question.
            pending = await session.get(PendingAgentAction, row.pending_action_id)
            if pending is not None and pending.status == PendingActionStatus.PENDING:
                pending.status = PendingActionStatus.CANCELLED
