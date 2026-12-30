"""Which Gmail connection a document came from, and whether it arrived
after deadline discovery started. Anything ambiguous or malformed must
come out as "not eligible" - a backfilled email must never look new."""
import uuid
from datetime import timedelta

import pytest

from wi_common.db.models import ConnectorSyncState, GoogleConnection, GoogleConnectionStatus, IngestionDocument
from wi_nudges.deadlines import eligibility

from .helpers import NOW


async def add_connection(session, user_id, email="me@example.com", connected_at=NOW - timedelta(days=1),
                         status=GoogleConnectionStatus.ACTIVE, started=None):
    connection = GoogleConnection(
        user_id=user_id, google_subject_id=f"sub-{uuid.uuid4().hex[:8]}", google_email=email,
        encrypted_refresh_token="test", granted_scopes=[], status=status, connected_at=connected_at,
    )
    session.add(connection)
    await session.flush()
    if started is not None:
        session.add(ConnectorSyncState(
            connection_id=connection.id, connector_type="gmail", resource_key="",
            extra={"nudges_discovery_started_at": started},
        ))
        await session.flush()
    return connection


async def add_document(session, user_id, **metadata):
    source_id = uuid.uuid4()
    document = IngestionDocument(
        id=uuid.uuid4(), user_id=user_id, source_type="GMAIL_MESSAGE", source_id=source_id,
        content_hash=uuid.uuid4().hex, doc_metadata=metadata,
    )
    session.add(document)
    await session.flush()
    return document


async def test_an_unknown_document_is_not_eligible(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        assert not await eligibility.source_received_after_discovery_started(session, user_id, uuid.uuid4(), NOW)


async def test_a_user_with_no_connection_is_not_eligible(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        document = await add_document(session, user_id, recipients="me@example.com")
        assert not await eligibility.received_after_discovery_started(session, document, NOW)


async def test_the_recorded_boundary_decides_and_a_naive_time_is_read_as_utc(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        connection = await add_connection(session, user_id, started=(NOW - timedelta(hours=1)).isoformat())
        document = await add_document(session, user_id, connection_id=str(connection.id))
        naive_after = (NOW - timedelta(minutes=30)).replace(tzinfo=None)
        naive_before = (NOW - timedelta(hours=2)).replace(tzinfo=None)
        assert await eligibility.received_after_discovery_started(session, document, naive_after)
        assert not await eligibility.received_after_discovery_started(session, document, naive_before)


async def test_a_garbled_boundary_falls_back_to_when_the_account_was_connected(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        connection = await add_connection(session, user_id, connected_at=NOW - timedelta(hours=3), started="not a date")
        document = await add_document(session, user_id, connection_id=str(connection.id))
        assert await eligibility.received_after_discovery_started(session, document, NOW - timedelta(hours=1))
        assert not await eligibility.received_after_discovery_started(session, document, NOW - timedelta(hours=5))


async def test_no_boundary_and_no_connected_at_is_never_eligible(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        connection = await add_connection(session, user_id, connected_at=None)
        document = await add_document(session, user_id, connection_id=str(connection.id))
        assert not await eligibility.received_after_discovery_started(session, document, NOW)


async def test_a_malformed_connection_id_falls_back_to_the_users_only_connection(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        await add_connection(session, user_id, started=(NOW - timedelta(hours=1)).isoformat())
        document = await add_document(session, user_id, connection_id="not-a-uuid")
        assert await eligibility.received_after_discovery_started(session, document, NOW)


async def test_another_users_connection_id_is_never_trusted(db, make_user):
    """A document pointing at someone else's connection must not borrow their boundary."""
    user_id, _ = await make_user()
    other_id, _ = await make_user()
    async with db.session() as session:
        theirs = await add_connection(session, other_id, email="them@example.com",
                                      started=(NOW - timedelta(days=30)).isoformat())
        document = await add_document(session, user_id, connection_id=str(theirs.id))
        assert not await eligibility.received_after_discovery_started(session, document, NOW)


async def test_legacy_mail_is_matched_to_the_connection_it_was_addressed_to(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        await add_connection(session, user_id, email="work@example.com", started=(NOW - timedelta(hours=1)).isoformat())
        await add_connection(session, user_id, email="home@example.com", status=GoogleConnectionStatus.DISCONNECTED,
                             started=(NOW - timedelta(hours=2)).isoformat())
        to_work = await add_document(session, user_id, recipients="Me <WORK@example.com>")
        to_home = await add_document(session, user_id, recipients="home@example.com")
        assert await eligibility.received_after_discovery_started(session, to_work, NOW)
        assert not await eligibility.received_after_discovery_started(session, to_home, NOW)   # historical mailbox


async def test_a_disconnected_connection_is_not_a_source(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        old = await add_connection(session, user_id, status=GoogleConnectionStatus.DISCONNECTED,
                                   started=(NOW - timedelta(hours=1)).isoformat())
        await add_connection(session, user_id, email="current@example.com")
        document = await add_document(session, user_id, connection_id=str(old.id), recipients="me@example.com")
        assert not await eligibility.received_after_discovery_started(session, document, NOW)
