"""/api/workspace, /api/connectors/*, /api/me (settings), /api/me/invite and
/waitlist end to end through the real FastAPI app against a disposable
Postgres: what a signed-in user sees and changes, that it is only ever their
own row, and how bad input and failing downstream services are reported.
wi_connectors, wi-super-root, Google and the LinkedIn lookup are faked."""
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select

from wi_common.db.models import ConnectorSyncState, GoogleConnection, GoogleConnectionStatus, User, WaitlistEntry
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures
from wi_connectors.wi_linkedin.schemas import LinkedInProfile
from wi_meta import Sent
from wi_web_service.api import account_deletion, google_connected, settings, workspace
from wi_web_service.auth import otp, session
from wi_web_service.config import get_settings

PHONE = "+918000000001"


@pytest.fixture
def asha(live_db):  # noqa: F811
    return live_db.user(name="Asha", phone_number=PHONE, avatar_url="https://img.test/a.png")


@pytest.fixture
def signed_in(client, asha):  # noqa: F811
    return sign_in(client, asha.id)


def _google(user_id, **fields):
    fields.setdefault("google_subject_id", f"sub-{uuid.uuid4().hex[:8]}")
    fields.setdefault("google_email", "asha@example.test")
    fields.setdefault("encrypted_refresh_token", "enc")
    return GoogleConnection(user_id=user_id, **fields)


# --- signed out -----------------------------------------------------------------------

@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/api/workspace"),
    ("PATCH", "/api/workspace/contact-channel"),
    ("POST", "/api/connectors/google/disconnect"),
    ("POST", "/api/connectors/sms/connect"),
    ("POST", "/api/connectors/sms/disconnect"),
    ("POST", "/api/connectors/linkedin/connect"),
    ("POST", "/api/connectors/linkedin/disconnect"),
    ("GET", "/api/me"),
    ("PATCH", "/api/me"),
    ("DELETE", "/api/me"),
    ("GET", "/api/me/invite"),
    ("GET", "/api/connectors/google/connect"),
    ("GET", "/connect/google"),
])
@requires_db
def test_every_account_route_needs_a_session(client, live_db, method, path):  # noqa: F811
    assert client.request(method, path, json={}, follow_redirects=False).status_code == 401


# --- workspace ------------------------------------------------------------------------

@requires_db
def test_a_new_workspace_has_nothing_connected(signed_in, monkeypatch):
    monkeypatch.setattr(get_settings().meta_whatsapp, "display_number", "+15550001111")
    body = signed_in.get("/api/workspace").json()

    assert body["name"] == "Asha" and body["phone_number"] == PHONE and body["reply_channel"] == "whatsapp"
    assert body["wi_whatsapp_number"] == "+15550001111"
    assert [(c["key"], c["connected"]) for c in body["connectors"]] == [("google", False), ("linkedin", False)]
    assert body["connected_count"] == 0


@requires_db
def test_the_workspace_shows_only_the_active_google_connection(signed_in, asha, live_db):  # noqa: F811
    other = live_db.user(phone_number="+918000000002")
    live_db.add(
        _google(asha.id, google_email="old@example.test", status=GoogleConnectionStatus.DISCONNECTED),
        _google(asha.id, google_email="asha@example.test", is_demo=True),
        _google(other.id, google_email="someone-else@example.test"),
    )
    google = signed_in.get("/api/workspace").json()["connectors"][0]
    assert google == {"key": "google", "name": "Google Workspace", "connected": True,
                      "google_email": "asha@example.test", "google_permissions": [], "delayed_google_sync": None, "linkedin_url": None, "is_demo": True}


@requires_db
def test_workspace_explains_delayed_sync_only_for_granted_services(signed_in, asha, live_db):  # noqa: F811
    now = datetime.now(UTC)
    grant = live_db.add(_google(asha.id, connected_at=now - timedelta(hours=2),
                               granted_scopes=["https://www.googleapis.com/auth/gmail.readonly"]))
    result = signed_in.get("/api/workspace").json()["connectors"][0]
    assert result["connected"] and result["delayed_google_sync"] == ["Gmail"]
    live_db.add(ConnectorSyncState(connection_id=grant.id, connector_type="gmail",
                                   sync_token="100", channel_expiration_at=now + timedelta(days=1)))
    assert signed_in.get("/api/workspace").json()["connectors"][0]["delayed_google_sync"] is None


@requires_db
def test_changing_the_reply_channel(signed_in, asha, live_db):  # noqa: F811
    response = signed_in.patch("/api/workspace/contact-channel", json={"reply_channel": "messages"})
    assert response.status_code == 200 and response.json()["reply_channel"] == "messages"
    assert live_db.get(User, asha.id).reply_channel == "messages"


@requires_db
def test_an_unknown_reply_channel_is_a_400(signed_in, asha, live_db):  # noqa: F811
    assert signed_in.patch("/api/workspace/contact-channel", json={"reply_channel": "pigeon"}).status_code == 400
    assert live_db.get(User, asha.id).reply_channel == "whatsapp"


@requires_db
def test_sms_is_just_a_stored_preference(signed_in, asha, live_db):  # noqa: F811
    live_db.sql("UPDATE users SET preferences = '{\"theme\": \"dark\"}' WHERE id = :id", id=asha.id)
    assert signed_in.post("/api/connectors/sms/connect").status_code == 200
    assert live_db.get(User, asha.id).preferences == {"theme": "dark", "sms_connected": True}
    signed_in.post("/api/connectors/sms/disconnect")
    assert live_db.get(User, asha.id).preferences == {"theme": "dark", "sms_connected": False}


# --- Google disconnect ------------------------------------------------------------------

@requires_db
@pytest.mark.parametrize("status", ["ACTIVE", "REAUTH_REQUIRED", "ERROR"])
def test_disconnecting_google_keeps_profile(signed_in, asha, live_db, monkeypatch, http, status):  # noqa: F811
    monkeypatch.setattr(account_deletion, "revoke_google_access", AsyncMock(return_value=True))
    connection = live_db.add(_google(asha.id, status=GoogleConnectionStatus(status)))
    details = signed_in.get("/api/workspace").json()["connectors"][0]
    assert details["google_email"] and details["connected"] == (status == "ACTIVE")
    body = signed_in.post("/api/connectors/google/disconnect").json()
    assert not body["connectors"][0]["connected"]
    assert body["name"] == asha.name and body["avatar_url"] == asha.avatar_url
    stored = live_db.get(GoogleConnection, connection.id)
    assert stored.status == GoogleConnectionStatus.DISCONNECTED and stored.disconnected_at is not None
    assert stored.encrypted_refresh_token == ""


@requires_db
def test_disconnecting_with_nothing_connected_is_a_404(signed_in, monkeypatch):
    end = AsyncMock()
    monkeypatch.setattr(workspace, "end_google_connection", end)
    assert signed_in.post("/api/connectors/google/disconnect").status_code == 404
    end.assert_not_awaited()


@requires_db
def test_nobody_can_disconnect_someone_elses_google(signed_in, live_db, monkeypatch):  # noqa: F811
    end = AsyncMock()
    monkeypatch.setattr(workspace, "end_google_connection", end)
    other = live_db.user(phone_number="+918000000002")
    connection = live_db.add(_google(other.id))

    assert signed_in.post("/api/connectors/google/disconnect").status_code == 404
    assert live_db.get(GoogleConnection, connection.id).status == GoogleConnectionStatus.ACTIVE
    end.assert_not_awaited()


# --- LinkedIn ---------------------------------------------------------------------------

@pytest.mark.parametrize(("raw", "normalized"), [
    ("https://www.linkedin.com/in/asha", "https://www.linkedin.com/in/asha"),
    ("my profile: linkedin.com/in/asha-r thanks", "https://linkedin.com/in/asha-r"),
    ("in.linkedin.com/in/asha", "https://in.linkedin.com/in/asha"),
    ("lnkd.in/abc", "https://lnkd.in/abc"),
    ("https://twitter.com/asha", None),
    ("", None),
])
def test_linkedin_links_are_found_and_normalized(raw, normalized):
    assert workspace._normalize_linkedin_url(raw) == normalized


@requires_db
def test_connecting_linkedin_stores_the_profile(signed_in, asha, live_db, monkeypatch):  # noqa: F811
    lookup = AsyncMock(return_value=LinkedInProfile(
        linkedin_url="https://linkedin.com/in/asha", found=True, source="v2", raw_snippet="raw",
        name="Asha R", headline="Engineer", skills=["Go"],
    ))
    monkeypatch.setattr(workspace, "lookup_linkedin_profile", lookup)

    body = signed_in.post("/api/connectors/linkedin/connect", json={"linkedin_url": "linkedin.com/in/asha"}).json()

    lookup.assert_awaited_once()
    assert lookup.await_args.args == ("https://linkedin.com/in/asha",)
    assert lookup.await_args.kwargs["user_id"] is not None  # attributed to the signed-in user
    linkedin = body["connectors"][1]
    assert linkedin["connected"] is True and linkedin["linkedin_url"] == "https://linkedin.com/in/asha"
    row = live_db.get(User, asha.id)
    assert row.linkedin_profile["headline"] == "Engineer" and row.linkedin_updated_at is not None

    body = signed_in.post("/api/connectors/linkedin/disconnect").json()
    assert body["connectors"][1]["connected"] is False
    assert live_db.get(User, asha.id).linkedin_profile is None


@requires_db
def test_a_link_that_is_not_linkedin_is_a_400_without_a_lookup(signed_in, monkeypatch):
    lookup = AsyncMock()
    monkeypatch.setattr(workspace, "lookup_linkedin_profile", lookup)
    assert signed_in.post("/api/connectors/linkedin/connect", json={"linkedin_url": "https://evil.test"}).status_code == 400
    lookup.assert_not_awaited()


@requires_db
def test_a_linkedin_profile_that_cannot_be_found_is_a_422(signed_in, asha, live_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(workspace, "lookup_linkedin_profile",
                        AsyncMock(return_value=LinkedInProfile(linkedin_url="https://linkedin.com/in/x", found=False, source="v2")))
    assert signed_in.post("/api/connectors/linkedin/connect", json={"linkedin_url": "linkedin.com/in/x"}).status_code == 422
    assert live_db.get(User, asha.id).linkedin_url is None


# --- settings (/api/me) -----------------------------------------------------------------

@requires_db
def test_me_fills_a_missing_time_zone_from_the_phone(signed_in, asha, live_db):  # noqa: F811
    body = signed_in.get("/api/me").json()
    assert body["timezone"] == "Asia/Kolkata" and body["name"] == "Asha"
    row = live_db.get(User, asha.id)
    assert (row.timezone, row.timezone_source) == ("Asia/Kolkata", "phone")


@requires_db
def test_me_keeps_a_stored_time_zone(signed_in, asha, live_db):  # noqa: F811
    live_db.sql("UPDATE users SET timezone = 'Europe/London', timezone_source = 'user' WHERE id = :id", id=asha.id)
    assert signed_in.get("/api/me").json()["timezone"] == "Europe/London"


@requires_db
def test_updating_me_merges_preferences_and_sets_the_time_zone(signed_in, asha, live_db):  # noqa: F811
    live_db.sql("UPDATE users SET preferences = '{\"theme\": \"dark\"}' WHERE id = :id", id=asha.id)
    body = signed_in.patch("/api/me", json={"preferences": {"improve_wi": False}, "timezone": "America/New_York"}).json()

    assert body["preferences"] == {"theme": "dark", "improve_wi": False} and body["timezone"] == "America/New_York"
    assert live_db.get(User, asha.id).timezone_source == "user"


@requires_db
def test_an_unknown_time_zone_changes_nothing(signed_in, asha, live_db):  # noqa: F811
    assert signed_in.patch("/api/me", json={"timezone": "Mars/Olympus"}).status_code == 400
    assert live_db.get(User, asha.id).timezone is None


@pytest.fixture
def whatsapp_codes(monkeypatch):
    sent = []
    monkeypatch.setattr(otp._whatsapp_client, "send_otp_template",
                        lambda to, template, lang, code: sent.append((to, code)) or Sent(wamid="wamid.test"))
    return sent


def _delete_code(signed_in, whatsapp_codes):
    assert signed_in.post("/api/me/delete-code").status_code == 200
    to, code = whatsapp_codes[-1]
    assert "+" + to == PHONE                       # the account's own number, nobody else's
    return code


@requires_db
def test_deleting_the_account_needs_a_fresh_whatsapp_code_then_signs_out(signed_in, asha, monkeypatch, whatsapp_codes):
    delete = AsyncMock()
    monkeypatch.setattr(account_deletion, "delete_account", delete)
    code = _delete_code(signed_in, whatsapp_codes)
    response = signed_in.request("DELETE", "/api/me", json={"code": code})

    assert response.status_code == 200 and response.json() == {"status": "deleted"}
    assert f'{session.SESSION_COOKIE}=""' in response.headers["set-cookie"]
    delete.assert_awaited_once_with(asha.id)


@requires_db
@pytest.mark.parametrize("body", [{"code": "000000"}, {}], ids=["wrong-code", "no-code"])
def test_a_session_alone_cannot_delete_the_account(signed_in, monkeypatch, whatsapp_codes, body):
    delete = AsyncMock()
    monkeypatch.setattr(account_deletion, "delete_account", delete)
    _delete_code(signed_in, whatsapp_codes)
    response = signed_in.request("DELETE", "/api/me", json=body)
    assert response.status_code in (401, 422)
    delete.assert_not_awaited()


@requires_db
def test_a_failed_deletion_is_a_503_and_keeps_the_session(signed_in, monkeypatch, whatsapp_codes):
    monkeypatch.setattr(account_deletion, "delete_account",
                        AsyncMock(side_effect=account_deletion.AccountDeletionFailed("super-root down")))
    response = signed_in.request("DELETE", "/api/me", json={"code": _delete_code(signed_in, whatsapp_codes)})
    assert response.status_code == 503 and "try again" in response.json()["detail"]
    assert "set-cookie" not in response.headers


@requires_db
def test_a_session_whose_row_vanishes_mid_request_is_signed_out(signed_in, asha, live_db, monkeypatch):  # noqa: F811
    # get_current_user found the row; it is gone by the time the update re-reads it.
    original = settings.signed_in_row

    async def deleted_meanwhile(db_session, user):
        await db_session.execute(select(User).where(User.id == user.id))
        live_db_user = await db_session.get(User, user.id)
        await db_session.delete(live_db_user)
        await db_session.flush()
        return await original(db_session, user)

    monkeypatch.setattr(settings, "signed_in_row", deleted_meanwhile)
    assert signed_in.patch("/api/me", json={"preferences": {}}).status_code == 401


# --- invite -----------------------------------------------------------------------------

@requires_db
def test_invite_counts_only_my_own_invitees(signed_in, asha, live_db):  # noqa: F811
    other = live_db.user(phone_number="+918000000002")
    live_db.user(phone_number="+918000000003", invited_by_id=asha.id)
    live_db.user(phone_number="+918000000004", invited_by_id=asha.id)
    live_db.user(phone_number="+918000000005", invited_by_id=other.id)
    assert signed_in.get("/api/me/invite").json() == {"invite_code": asha.invite_code, "invited_count": 2}


# --- waitlist ---------------------------------------------------------------------------

@requires_db
def test_joining_the_waitlist_and_fixing_a_typo(client, live_db):  # noqa: F811
    assert client.post("/waitlist", json={"phone_number": "+91 80000 00009", "email": "asha@exmaple.com"}).json() == {"status": "joined"}
    assert client.post("/waitlist", json={"phone_number": "+918000000009", "email": "asha@example.com"}).status_code == 200
    rows = live_db.scalars(select(WaitlistEntry))
    assert [(r.phone_number, r.email) for r in rows] == [("+918000000009", "asha@example.com")]


@pytest.mark.parametrize(("body", "detail"), [
    ({"phone_number": "not a phone", "email": "a@example.com"}, "valid phone number"),
    ({"phone_number": "+918000000009", "email": "not-an-email"}, "valid email"),
])
@requires_db
def test_bad_waitlist_input_is_a_plain_400(client, live_db, body, detail):  # noqa: F811
    response = client.post("/waitlist", json=body)
    assert response.status_code == 400 and detail in response.json()["detail"]
    assert live_db.scalars(select(WaitlistEntry)) == []


# --- after Google connects (best-effort calls to other services) -------------------------

@pytest.fixture
def http(monkeypatch):
    """Routes google_connected/account_deletion's httpx calls to a handler."""
    state = {"calls": [], "status": 200, "raise": None}

    def handler(request):
        state["calls"].append((request.method, str(request.url)))
        if state["raise"]:
            raise state["raise"]
        return httpx.Response(state["status"], json={"status": "watching"})

    real = httpx.AsyncClient

    def client_factory(**kwargs):
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(google_connected.httpx, "AsyncClient", client_factory)
    return state


async def test_registering_the_gmail_watch_calls_wi_connectors(http):
    await google_connected.register_gmail_watch("u1")
    assert http["calls"] == [("POST", f"{get_settings().admin.ingestion_url}/push/gmail/watch/u1")]


async def test_notifying_super_root_of_a_connection(http):
    await google_connected.notify_google_connected("u1")
    assert http["calls"] == [("POST", f"{get_settings().admin.super_root_url}/internal/google-connected")]


@pytest.mark.parametrize("failure", ["status", "network"])
async def test_a_failing_downstream_service_is_logged_not_raised(http, caplog, failure):
    if failure == "status":
        http["status"] = 503
    else:
        http["raise"] = httpx.ConnectError("refused")
    await google_connected.register_gmail_watch("u1")
    await google_connected.notify_google_connected("u1")
    assert "failed to register Google watches" in caplog.text and "failed to notify wi-super-root" in caplog.text


@requires_db
def test_ending_a_connection_survives_unreachable_services_and_an_unconfirmed_revoke(live_db, http, monkeypatch, caplog):  # noqa: F811
    http["raise"] = httpx.ConnectError("refused")
    revoke = AsyncMock(return_value=False)
    monkeypatch.setattr(account_deletion, "revoke_google_access", revoke)
    user = live_db.user(phone_number="+918000000002")
    connection = live_db.add(_google(user.id, encrypted_refresh_token="enc-token"))

    assert run(account_deletion.end_google_connection(connection.id, user.id)) is False

    revoke.assert_awaited_once_with("enc-token")
    stored = live_db.get(GoogleConnection, connection.id)
    assert stored.status == GoogleConnectionStatus.DISCONNECTED and stored.encrypted_refresh_token == ""
    assert "could not reach wi_connectors" in caplog.text and "revocation not confirmed" in caplog.text
