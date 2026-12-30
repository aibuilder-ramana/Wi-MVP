"""End to end through the real pipeline, against a disposable Postgres:

    Gmail (fake) -> sync_user -> ingest_item -> IngestionDocument + outbox event
      -> outbox relay -> Kafka producer (fake: records the exact bytes)
      -> wi_nudges consumer (real glue + intake) -> deadline suggestion

Real: every line of wi_connectors' sync/ingest/persistence/lock code, the
GmailConnector and GmailProcessor, the outbox relay loop, the consumer's
with_content glue and wi_nudges' deadline intake, and Postgres itself.
Faked only at the outside edges: Google's token refresh and Gmail API, the
LLM (noise filter, cleaning, deadline extraction), and the Kafka producer.
"""
import asyncio
import base64
import json
import uuid
from types import SimpleNamespace

import pytest
from googleapiclient.errors import HttpError
from sqlalchemy import func, select

from wi_common.config import get_settings
from wi_common.db.models import (
    ConnectorSyncState,
    DeadlineSuggestion,
    IngestionDocument,
    IngestionEvent,
)
from wi_common.events import log as event_log
from wi_connectors.config import get_settings as get_connector_settings
from wi_connectors.core import connections, ingest, sync
from wi_connectors.wi_google import connector as gmail_module
from wi_connectors.wi_google import processor as processor_module

from .conftest import NOW, RECEIVED

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")

pytestmark = pytest.mark.asyncio

SUBJECT = "Your electricity bill"
SENDER = "City Power Billing <billing@citypower.example>"
BODY = "Electricity bill ₹1,800 due 25 Nov. Pay online to avoid a late fee."
EVIDENCE = "Electricity bill ₹1,800 due 25 Nov"
DEADLINE_ANSWER = json.dumps({"deadline": {
    "kind": "payment", "amount": "₹1,800", "account_ref": None, "due_date": "2026-11-25",
    "evidence": EVIDENCE, "confidence": "high", "already_handled": False,
}})


# --------------------------------------------------------------- the fakes

def gmail_message(message_id: str, body: str = BODY, subject: str = SUBJECT) -> dict:
    """What Gmail's messages.get(format='full') returns."""
    return {
        "id": message_id, "threadId": f"thread-{message_id}", "historyId": "150", "labelIds": ["INBOX"],
        "snippet": body[:80], "internalDate": str(int(RECEIVED.timestamp() * 1000)),
        "payload": {
            "mimeType": "text/plain",
            "headers": [
                {"name": "Subject", "value": subject}, {"name": "From", "value": SENDER},
                {"name": "To", "value": "me@example.com"},
            ],
            "body": {"data": base64.urlsafe_b64encode(body.encode()).decode()},
        },
    }


class _Call:
    def __init__(self, answer):
        self._answer = answer

    def execute(self):
        return self._answer()


class FakeGmail:
    """The slice of googleapiclient's Gmail service the connector uses.
    history.list reports `added` ids and moves the mailbox to `history_id`;
    messages.get returns `bodies[id]`, or raises it if it's an exception."""

    def __init__(self):
        self.added: list[str] = []
        self.history_id = "200"
        self.bodies: dict[str, dict | Exception] = {}
        self.fetched: list[str] = []

    def users(self):
        return self

    def history(self):
        return SimpleNamespace(list=self._history_list)

    def messages(self):
        return SimpleNamespace(get=self._get)

    def _history_list(self, **kwargs):
        added = [{"message": {"id": mid, "labelIds": ["INBOX"]}} for mid in self.added]
        return _Call(lambda: {"history": [{"messagesAdded": added}], "historyId": self.history_id})

    def _get(self, **kwargs):
        def answer():
            self.fetched.append(kwargs["id"])
            value = self.bodies[kwargs["id"]]
            if isinstance(value, Exception):
                raise value
            return value
        return _Call(answer)


class FakeLlmClient:
    """llm_gateway client stand-in for the connector's noise filter and
    email cleaner: keeps every email, returns the text unchanged."""

    def __init__(self):
        self.calls: list[str] = []

    def complete(self, system: str, prompt: str, max_tokens: int) -> str:
        self.calls.append(system[:40])
        return "KEEP" if "SKIP" in system else prompt


class FakeProducer:
    """The Kafka producer boundary: records every send, acks immediately."""

    def __init__(self):
        self.sent: list[tuple[str, bytes, bytes]] = []

    async def send_and_wait(self, topic, value=None, key=None):
        self.sent.append((topic, value, key))


class FakeExtractor:
    """The deadline extractor model (wi_nudges.deadlines.llm.complete)."""

    def __init__(self, answer: str = DEADLINE_ANSWER):
        self.answer = answer
        self.calls = 0

    async def __call__(self, system: str, user: str, usage) -> str:
        self.calls += 1
        self.usage = usage
        return self.answer


class _FakeOAuth:
    async def refresh_access_token(self, connection_id, encrypted_refresh_token, scopes, *, raise_on_invalid_grant=False):
        return {"access_token": "test-access-token", "refresh_token": "test-refresh-token"}


@pytest.fixture
def gmail(monkeypatch):
    """Google faked at its API boundary; the connector's own authenticate()
    still runs and gets this service from googleapiclient's build()."""
    service = FakeGmail()
    monkeypatch.setattr(connections, "GoogleOAuthManager", _FakeOAuth)
    monkeypatch.setattr(gmail_module, "build", lambda *args, **kwargs: service)
    llm = FakeLlmClient()
    monkeypatch.setattr(gmail_module, "build_client", lambda *args, **kwargs: llm)
    monkeypatch.setattr(processor_module, "build_client", lambda *args, **kwargs: llm)
    # The per-user pacing (100 Google calls/min) is real but would add 0.6s per call here.
    monkeypatch.setattr(get_connector_settings().sync, "rate_limit_per_minute", 60_000)
    return service


@pytest.fixture
def producer(monkeypatch):
    fake = FakeProducer()
    monkeypatch.setattr(event_log, "_producer", fake)
    return fake


@pytest.fixture
def deadlines_on(monkeypatch, gmail_user):
    from wi_nudges.config import NudgesConfig, get_config

    cfg = get_config()
    for name, field in NudgesConfig.model_fields.items():
        monkeypatch.setattr(cfg, name, field.get_default(call_default_factory=True))
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_plumbing_enabled", True)
    monkeypatch.setattr(flags, "nudges_enabled", True)
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", True)
    monkeypatch.setattr(flags, "nudges_commitments_enabled", False)
    monkeypatch.setattr(flags, "nudges_allowlist", gmail_user.phone)


# --------------------------------------------------------------- helpers

async def count(db, model, *where) -> int:
    async with db.session() as session:
        return (await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one()


async def all_rows(db, model):
    async with db.session() as session:
        return list((await session.execute(select(model))).scalars().all())


async def checkpoint(db, connection_id) -> str | None:
    async with db.session() as session:
        return (await session.execute(select(ConnectorSyncState.sync_token).where(
            ConnectorSyncState.connection_id == connection_id, ConnectorSyncState.connector_type == "gmail",
        ))).scalar_one()


class _OnePass(asyncio.Event):
    """A stop flag that reads "go" once, then "stop": the real relay loop
    runs exactly one pass (and commits it) and returns."""

    def __init__(self):
        super().__init__()
        self._checked = False

    def is_set(self) -> bool:
        checked, self._checked = self._checked, True
        return checked


async def relay_once() -> None:
    """One pass of the real outbox relay loop."""
    await asyncio.wait_for(event_log.run_outbox_relay_loop(stop=_OnePass(), poll_interval_seconds=0), 5)


# --------------------------------------------------------------- 1. ingest + relay

async def test_a_gmail_message_is_recorded_ids_only_relayed_once_and_its_text_cleared(
    db, gmail_user, gmail, producer,
):
    gmail.added = ["m-bill"]
    gmail.bodies = {"m-bill": gmail_message("m-bill")}

    outcome = await sync.sync_user(gmail_user.id, ["gmail"])
    assert outcome["gmail"]["created"] == 1 and outcome["gmail"]["errors"] == 0

    # One IngestionDocument, holding ids only - no subject, sender or body.
    (document,) = await all_rows(db, IngestionDocument)
    assert document.user_id == gmail_user.id and document.source_type == "GMAIL_MESSAGE"
    assert set(document.doc_metadata) <= set(ingest.STORED_METADATA_KEYS)
    assert document.doc_metadata["message_id"] == "m-bill"
    assert "₹1,800" not in json.dumps(document.doc_metadata, ensure_ascii=False)

    # One outbox event carrying the text, written in the same transaction.
    (event,) = await all_rows(db, IngestionEvent)
    assert event.source_id == document.source_id and event.content_hash == document.content_hash
    assert BODY in event.content and event.event_metadata["sender"] == SENDER
    assert await checkpoint(db, gmail_user.connection_id) == "200"

    # The same message again - Gmail repeats it in history, or the item is
    # re-ingested directly: nothing new is fetched, recorded or emitted.
    gmail.fetched.clear()
    again = await sync.sync_user(gmail_user.id, ["gmail"])
    assert again["gmail"]["created"] == 0 and again["gmail"]["errors"] == 0 and gmail.fetched == []
    parsed = gmail_module.GmailConnector._parse_message(None, gmail_message("m-bill"))  # type: ignore[arg-type]
    direct = await ingest.ingest_item(gmail_user.id, gmail_user.connection_id, "gmail", parsed)
    assert direct["status"] == "unchanged"
    assert await count(db, IngestionDocument) == 1 and await count(db, IngestionEvent) == 1

    # The relay publishes it to ingestion-events, keyed by user, then deletes
    # the outbox row: no email content is left anywhere in Postgres.
    await relay_once()
    (topic, value, key) = producer.sent[0]
    assert topic == "ingestion-events" and key == str(gmail_user.id).encode()
    message = json.loads(value)
    assert message["id"] == event.id and BODY in message["content"] and message["metadata"]["sender"] == SENDER
    assert await count(db, IngestionEvent) == 0

    # A second relay pass publishes nothing more (the row is gone), and the
    # same email arriving again is still recognised: deduplication lives in
    # ingestion_documents, not in the outbox.
    await relay_once()
    assert len(producer.sent) == 1
    again = await ingest.ingest_item(gmail_user.id, gmail_user.connection_id, "gmail", parsed)
    assert again["status"] == "unchanged" and await count(db, IngestionEvent) == 0


# --------------------------------------------------------------- 2. into wi_nudges

async def test_the_relayed_event_becomes_one_deadline_suggestion_even_if_delivered_twice(
    db, gmail_user, gmail, producer, deadlines_on,
):
    from wi_nudges import ingestion_consumer

    gmail.added = ["m-bill"]
    gmail.bodies = {"m-bill": gmail_message("m-bill")}
    await sync.sync_user(gmail_user.id, ["gmail"])
    await relay_once()
    (_topic, value, _key) = producer.sent[0]

    # The consumer's real per-message function, exactly as run() builds it.
    extractor = FakeExtractor()
    process = event_log.with_content(ingestion_consumer.build_handler(extractor, "test-model", clock=lambda: NOW))
    await process(json.loads(value))
    await process(json.loads(value))       # Kafka is at-least-once: the same message again

    (suggestion,) = await all_rows(db, DeadlineSuggestion)
    assert suggestion.user_id == gmail_user.id and suggestion.status == "PENDING"
    assert suggestion.kind == "payment" and suggestion.amount_norm == "INR 1800.00"
    assert suggestion.due_date.isoformat() == "2026-11-25" and suggestion.evidence == EVIDENCE
    assert suggestion.remind_at is not None
    assert extractor.calls == 1            # the redelivery stopped before the model


# --------------------------------------------------------------- 3. failure path

async def test_an_item_that_fails_mid_sync_keeps_the_checkpoint_and_is_retried_next_time(db, gmail_user, gmail):
    gmail.added = ["m-ok", "m-bad"]
    forbidden = HttpError(SimpleNamespace(status=403, reason="Forbidden"), b"{}")
    gmail.bodies = {
        "m-ok": gmail_message("m-ok", subject="Receipt"),
        "m-bad": forbidden,
    }

    first = await sync.sync_user(gmail_user.id, ["gmail"])
    assert first["gmail"]["errors"] == 1
    assert await checkpoint(db, gmail_user.connection_id) == "100"      # not moved past the failure
    assert await count(db, IngestionDocument) == 1                       # what finished is kept

    # Gmail recovers. The next push syncs from the same checkpoint: the
    # recorded message is not fetched again, the failed one is retried.
    gmail.bodies["m-bad"] = gmail_message("m-bad", subject="Statement")
    gmail.fetched.clear()
    second = await sync.sync_user(gmail_user.id, ["gmail"])
    assert second["gmail"]["errors"] == 0 and second["gmail"]["created"] == 1
    assert gmail.fetched == ["m-bad"]
    assert await checkpoint(db, gmail_user.connection_id) == "200"
    documents = await all_rows(db, IngestionDocument)
    assert sorted(d.doc_metadata["message_id"] for d in documents) == ["m-bad", "m-ok"]
    assert await count(db, IngestionEvent) == 2
