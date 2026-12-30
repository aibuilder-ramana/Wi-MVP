"""Calendar push: the event text, the syncToken sync, the webhook, and the
channel lifecycle. Google, Kafka and the database are all faked."""
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from googleapiclient.errors import HttpError

from wi_common.google.oauth import InvalidGoogleGrant
from wi_connectors.core import persistence
from wi_connectors.core.connector import ConnectorConfig
from wi_connectors.core.ingest import STORED_METADATA_KEYS, hash_content, stored_metadata
from wi_connectors.wi_google import api as google_api
from wi_connectors.wi_google import calendar_watch
from wi_connectors.wi_google.calendar_connector import CalendarConnector
from wi_connectors.wi_google.calendar_processor import CalendarProcessor

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")

NOW = datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def _event(event_id="e1", **fields):
    base = {
        "id": event_id,
        "status": "confirmed",
        "summary": "Design review",
        "updated": _iso(NOW),
        "start": {"dateTime": "2026-11-13T10:00:00-08:00", "timeZone": "America/Los_Angeles"},
        "end": {"dateTime": "2026-11-13T11:00:00-08:00", "timeZone": "America/Los_Angeles"},
    }
    base.update(fields)
    return base


# --- processor ---------------------------------------------------------------

async def test_an_event_becomes_readable_text_with_its_people_and_time():
    out = await CalendarProcessor().process(_event(
        location="Room 4",
        hangoutLink="https://meet.google.com/abc",
        organizer={"email": "ana@x.com", "displayName": "Ana"},
        attendees=[
            {"email": "me@x.com", "self": True, "responseStatus": "accepted"},
            {"email": "bo@x.com", "responseStatus": "tentative"},
            {"email": "room@resource.calendar.google.com", "resource": True},
        ],
        description="<p>Agenda:<br>1. <b>budget</b></p>",
    ), user_id=TEST_USER)
    text = out["content"]
    assert text.startswith("Calendar event: Design review")
    assert "When: 2026-11-13T10:00:00-08:00 to 2026-11-13T11:00:00-08:00 (America/Los_Angeles)" in text
    assert "Where: Room 4" in text and "Video call: https://meet.google.com/abc" in text
    assert "Organizer: Ana <ana@x.com>" in text
    assert "me@x.com (accepted) [you]" in text and "bo@x.com (tentative)" in text
    assert "resource.calendar" not in text
    assert "Agenda:" in text and "budget" in text and "<b>" not in text
    assert out["metadata"]["attendees"] == ["me@x.com", "bo@x.com"]
    assert out["metadata"]["event_id"] == "e1" and out["title"] == "Event: Design review"


async def test_all_day_and_cancelled_events():
    all_day = await CalendarProcessor().process(_event(start={"date": "2026-11-20"}, end={"date": "2026-11-21"}), user_id=TEST_USER)
    assert "When: All day, 2026-11-20 to 2026-11-21 (end exclusive)" in all_day["content"]
    assert all_day["metadata"]["all_day"] is True

    cancelled = await CalendarProcessor().process({"id": "e1", "status": "cancelled"}, user_id=TEST_USER)
    assert cancelled["content"] == "Calendar event cancelled: (no title)"
    assert cancelled["metadata"]["status"] == "cancelled"


async def test_only_googles_bookkeeping_changing_gives_the_same_content():
    before = await CalendarProcessor().process(_event(etag="1", updated="2026-11-01T00:00:00Z"), user_id=TEST_USER)
    after = await CalendarProcessor().process(_event(etag="2", updated="2026-11-02T00:00:00Z"), user_id=TEST_USER)
    assert hash_content(before["content"]) == hash_content(after["content"])


async def test_only_ids_are_stored_on_the_document_row():
    out = await CalendarProcessor().process(_event(attendees=[{"email": "bo@x.com"}]), user_id=TEST_USER)
    kept = stored_metadata(out["metadata"])
    assert set(kept) <= set(STORED_METADATA_KEYS)
    assert kept == {"connector_type": "calendar", "event_id": "e1"}


async def test_source_id_is_stable_per_connection_and_event():
    conn = uuid.uuid4()
    a, when = persistence.calendar_identity(conn, _event(updated="2026-11-02T03:04:05Z"))
    b, _ = persistence.calendar_identity(conn, _event())
    assert a == b != persistence.calendar_source_id(uuid.uuid4(), "e1")
    assert when == datetime(2026, 11, 2, 3, 4, 5, tzinfo=UTC)


# --- connector -----------------------------------------------------------------

class _FakeEvents:
    def __init__(self, pages, error_on_token=None):
        self.pages, self.error_on_token, self.calls = pages, error_on_token, []

    def list(self, **params):
        self.calls.append(params)
        if self.error_on_token and params.get("syncToken") == self.error_on_token:
            raise HttpError(SimpleNamespace(status=410, reason="Gone"), b"")
        key = params.get("pageToken") or ("sync" if params.get("syncToken") else "full")
        return SimpleNamespace(execute=lambda: self.pages[key])


def _connector(pages, sync_token=None, error_on_token=None):
    config = ConnectorConfig("calendar", uuid.uuid4(), uuid.uuid4(), "at", "rt", [], {"catchup_days": 3, "max_retries": 0})
    connector = CalendarConnector(config, {"last_sync_token": sync_token} if sync_token else None)
    events = _FakeEvents(pages, error_on_token)
    connector._service = SimpleNamespace(events=lambda: events)
    return connector, events


async def _collect(connector):
    return [e async for e in connector.fetch_new_items_since_checkpoint()]


async def test_incremental_sync_passes_on_every_change_across_pages_then_moves_the_token():
    connector, events = _connector({
        "sync": {"items": [_event("a"), {"id": "b", "status": "cancelled"}], "nextPageToken": "p2"},
        "p2": {"items": [_event("c", updated="2020-01-01T00:00:00Z"), _event("w", eventType="workingLocation")],
               "nextSyncToken": "tok2"},
    }, sync_token="tok1")
    got = await _collect(connector)
    assert [e["id"] for e in got] == ["a", "b", "c"]
    assert all(e["calendar_id"] == "primary" for e in got)
    assert connector.sync_state.last_sync_token == "tok2"
    assert events.calls[0] == {"calendarId": "primary", "maxResults": 250, "syncToken": "tok1"}
    assert events.calls[1] == {"calendarId": "primary", "maxResults": 250, "pageToken": "p2"}


async def test_first_sync_lists_everything_but_passes_on_only_recent_changes():
    connector, events = _connector({"full": {"items": [
        _event("recent"),
        _event("old", updated=_iso(NOW - timedelta(days=30))),
        _event("gone", status="cancelled"),
        _event("bday", eventType="birthday"),
    ], "nextSyncToken": "tok"}})
    got = await _collect(connector)
    assert [e["id"] for e in got] == ["recent"]
    assert connector.sync_state.last_sync_token == "tok"
    assert "syncToken" not in events.calls[0] and "timeMin" not in events.calls[0]


async def test_an_expired_sync_token_falls_back_to_the_catch_up():
    connector, events = _connector(
        {"full": {"items": [_event("recent")], "nextSyncToken": "fresh"}},
        sync_token="stale", error_on_token="stale",
    )
    got = await _collect(connector)
    assert [e["id"] for e in got] == ["recent"] and connector.sync_state.last_sync_token == "fresh"


async def test_the_token_does_not_move_if_paging_fails_midway():
    connector, _ = _connector({"sync": {"items": [_event("a")], "nextPageToken": "missing"}}, sync_token="tok1")
    with pytest.raises(KeyError):
        await _collect(connector)
    assert connector.sync_state.last_sync_token == "tok1"


# --- webhook -------------------------------------------------------------------

@pytest.fixture
def webhook(monkeypatch):
    state = SimpleNamespace(published=[], channel=None, fail=False)

    async def find_active_channel(channel_id, connector_type):
        assert connector_type == "calendar"
        return state.channel if channel_id == "ch1" else None

    async def publish(topic, key, payload):
        if state.fail:
            raise RuntimeError("kafka down")
        state.published.append((topic, key, payload))

    monkeypatch.setattr(persistence, "find_active_channel", find_active_channel)
    monkeypatch.setattr(google_api, "publish", publish)
    app = FastAPI()
    app.include_router(google_api.router)
    state.client = TestClient(app)
    state.user_id = uuid.uuid4()
    state.channel = {"connection_id": uuid.uuid4(), "user_id": state.user_id, "token": "secret"}
    return state


def _notify(webhook, channel="ch1", token="secret", state="exists"):
    return webhook.client.post("/webhooks/google-calendar", headers={
        "X-Goog-Channel-ID": channel, "X-Goog-Channel-Token": token, "X-Goog-Resource-State": state,
    })


def test_a_valid_notification_queues_a_sync_for_that_user(webhook):
    response = _notify(webhook)
    assert response.status_code == 200 and response.json() == {"status": "accepted"}
    [(topic, key, payload)] = webhook.published
    assert topic == "calendar-push-notifications" and key == str(webhook.user_id)
    assert payload["user_id"] == str(webhook.user_id)


def test_a_wrong_or_missing_token_is_refused(webhook):
    assert _notify(webhook, token="guess").status_code == 401
    assert _notify(webhook, token="").status_code == 401
    assert webhook.published == []


def test_unknown_channels_and_the_initial_sync_message_are_ignored(webhook):
    assert _notify(webhook, channel="old").json() == {"status": "ignored"}
    assert _notify(webhook, state="sync").json() == {"status": "ignored"}
    assert webhook.published == []


def test_a_kafka_failure_returns_500_so_google_retries(webhook):
    webhook.fail = True
    assert _notify(webhook).status_code == 500


# --- channel lifecycle ---------------------------------------------------------------

@pytest.fixture
def google(monkeypatch):
    state = SimpleNamespace(watch_bodies=[], stopped=[], saved=[], published=[], sync_state=None, channel=None)
    connection = SimpleNamespace(
        id=uuid.uuid4(), encrypted_refresh_token="enc",
        granted_scopes=["https://www.googleapis.com/auth/calendar"],
    )
    state.connection = connection

    class _Service:
        def events(self):
            def watch(calendarId, body):
                state.watch_bodies.append((calendarId, body))
                expiry = int((NOW + timedelta(days=7)).timestamp() * 1000)
                return SimpleNamespace(execute=lambda: {"resourceId": "res-new", "expiration": str(expiry)})
            return SimpleNamespace(watch=watch)

        def channels(self):
            return SimpleNamespace(stop=lambda body: SimpleNamespace(execute=lambda: state.stopped.append(body)))

    class _OAuth:
        async def refresh_access_token(self, *a, **kw):
            return {"access_token": "at"}

        def build_service(self, *a):
            return _Service()

    async def active_connections(user_id):
        return [connection]

    async def get_watch_channel(connection_id, connector_type):
        return state.channel

    async def save_watch_channel(connection_id, connector_type, **kwargs):
        state.saved.append(kwargs)

    async def load_sync_state(connection_id, connector_type):
        return state.sync_state

    async def get_connection_by_id(connection_id):
        return connection

    async def publish(topic, key, payload):
        state.published.append((topic, payload))

    monkeypatch.setattr(calendar_watch, "GoogleOAuthManager", _OAuth)
    monkeypatch.setattr(calendar_watch, "publish", publish)
    monkeypatch.setattr(persistence, "get_active_connections_for_user", active_connections)
    monkeypatch.setattr(persistence, "get_watch_channel", get_watch_channel)
    monkeypatch.setattr(persistence, "save_watch_channel", save_watch_channel)
    monkeypatch.setattr(persistence, "load_sync_state", load_sync_state)
    monkeypatch.setattr(persistence, "get_connection_by_id", get_connection_by_id)
    monkeypatch.setattr(calendar_watch, "get_settings", lambda: SimpleNamespace(
        app=SimpleNamespace(calendar_webhook_url="https://ingest.example/webhooks/google-calendar")))
    return state


async def test_first_registration_creates_a_channel_with_a_secret_and_queues_the_first_sync(google):
    result = await calendar_watch.register_watch(uuid.uuid4())
    assert result["status"] == "watching"
    [(calendar_id, body)] = google.watch_bodies
    assert calendar_id == "primary" and body["type"] == "web_hook"
    assert body["address"] == "https://ingest.example/webhooks/google-calendar"
    assert len(body["token"]) >= 40 and body["params"] == {"ttl": str(7 * 24 * 3600)}
    [saved] = google.saved
    assert saved["channel_id"] == body["id"] and saved["channel_token"] == body["token"]
    assert saved["channel_resource_id"] == "res-new"
    assert [t for t, _ in google.published] == ["calendar-push-notifications"]
    assert google.stopped == []


async def test_renewal_replaces_the_old_channel_and_does_not_resync(google):
    google.channel = {"channel_id": "old", "resource_id": "res-old", "expiration_at": NOW + timedelta(hours=5)}
    google.sync_state = {"last_sync_token": "tok"}
    await calendar_watch.renew_if_expiring(uuid.uuid4())
    assert len(google.watch_bodies) == 1
    assert google.stopped == [{"id": "old", "resourceId": "res-old"}]
    assert google.published == []


async def test_no_renewal_while_the_channel_has_days_left(google):
    google.channel = {"channel_id": "c", "resource_id": "r", "expiration_at": NOW + timedelta(days=5)}
    await calendar_watch.renew_if_expiring(uuid.uuid4())
    assert google.watch_bodies == []


async def test_nothing_happens_without_a_webhook_address_or_calendar_scope(google, monkeypatch):
    google.connection.granted_scopes = ["https://www.googleapis.com/auth/gmail.readonly"]
    assert (await calendar_watch.register_watch(uuid.uuid4()))["status"] == "no_calendar_connection"
    monkeypatch.setattr(calendar_watch, "get_settings", lambda: SimpleNamespace(app=SimpleNamespace(calendar_webhook_url="")))
    assert (await calendar_watch.register_watch(uuid.uuid4()))["status"] == "not_configured"
    assert google.watch_bodies == []


async def test_disconnect_stops_the_channel_at_google_and_forgets_it(google):
    google.channel = {"channel_id": "c", "resource_id": "r", "expiration_at": NOW}
    assert (await calendar_watch.stop_watch(google.connection.id))["status"] == "stopped"
    assert google.stopped == [{"id": "c", "resourceId": "r"}]
    assert google.saved == [{}]


async def test_watch_only_requests_reconnect_after_a_current_invalid_grant(google, monkeypatch):
    refresh = AsyncMock(return_value=None)
    change = AsyncMock(return_value=True)
    monkeypatch.setattr(calendar_watch.GoogleOAuthManager, "refresh_access_token", refresh)
    monkeypatch.setattr(calendar_watch, "mark_reauth_required_once", change)
    assert await calendar_watch.register_watch(TEST_USER) == {"status": "retry_later"}
    change.assert_not_called()
    refresh.side_effect = InvalidGoogleGrant
    assert await calendar_watch.register_watch(TEST_USER) == {"status": "reauth_required"}
    change.assert_awaited_once_with(google.connection.id, TEST_USER, "enc")
    change.return_value = False  # a newer credential won the race
    assert await calendar_watch.register_watch(TEST_USER) == {"status": "retry_later"}
    assert not google.watch_bodies
