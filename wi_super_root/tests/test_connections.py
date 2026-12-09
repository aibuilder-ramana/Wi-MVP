"""The connection helpers every Google / Swiggy / LinkedIn tool leans on,
against a real Postgres: finding the active connection, what a failed token
refresh does to it (REAUTH_REQUIRED, once), the connect / reconnect prompts
(template first, plain link when the template send fails), and saving a
LinkedIn profile. Google, Swiggy, Meta and the LinkedIn lookup are faked."""
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select

from wi_common.db.models import (
    GoogleConnection,
    GoogleConnectionStatus,
    SwiggyConnection,
    SwiggyConnectionStatus,
    User,
)
from wi_common.security.whatsapp_signing import verify_token
from wi_meta import Rejected, Sent
from wi_super_root.agent.connections import google, linkedin, swiggy
from wi_super_root.tests._pg import add_user, bound_database, needs_db

pytestmark = needs_db


@pytest_asyncio.fixture
async def db():
    async with bound_database(GoogleConnection, SwiggyConnection) as manager:
        yield manager


async def _google(db, user_id, status=GoogleConnectionStatus.ACTIVE, subject="sub-1", email="me@example.test",
                  connected_at=None):
    connection_id = uuid.uuid4()
    async with db.session() as session:
        session.add(GoogleConnection(
            id=connection_id, user_id=user_id, google_subject_id=subject, google_email=email,
            encrypted_refresh_token="enc", granted_scopes=[google.GMAIL_SEND_SCOPE], status=status,
            **({"connected_at": connected_at} if connected_at else {}),
        ))
    return connection_id


async def _google_status(db, connection_id):
    async with db.session() as session:
        return (await session.get(GoogleConnection, connection_id)).status


class FakeOAuth:
    """Stands in for GoogleOAuthManager: refresh returns `token` (None = failed)."""
    token: dict | None = {"access_token": "live-token"}
    built: list = []

    async def refresh_access_token(self, connection_id, encrypted_refresh_token, scopes):
        return self.token

    def build_service(self, connection, access_token, name, version):
        FakeOAuth.built.append((connection.id, access_token, name, version))
        return SimpleNamespace(api=name)


@pytest.fixture
def oauth(monkeypatch):
    FakeOAuth.token = {"access_token": "live-token"}
    FakeOAuth.built = []
    monkeypatch.setattr(google, "GoogleOAuthManager", FakeOAuth)
    return FakeOAuth


class FakeWhatsApp:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def send_cta_url_button(self, *args):
        self.calls.append(("cta_url", args))
        return self.result

    def send_template(self, *args):
        self.calls.append(("template", args))
        return self.result


# --- Google: finding a usable connection ------------------------------------------

async def test_no_connection_at_all(db, oauth):
    user_id = await add_user(db)
    assert await google.authed_service(user_id, "gmail", "v1") == (None, None)


async def test_only_an_active_connection_is_used(db, oauth):
    user_id = await add_user(db)
    await _google(db, user_id, status=GoogleConnectionStatus.REAUTH_REQUIRED)
    assert await google.authed_service(user_id, "gmail", "v1") == (None, None)


async def test_an_active_connection_builds_the_service_with_a_fresh_token(db, oauth):
    user_id = await add_user(db)
    connection_id = await _google(db, user_id)
    service, connection = await google.authed_service(user_id, "calendar", "v3")
    assert service.api == "calendar" and connection.id == connection_id
    assert oauth.built == [(connection_id, "live-token", "calendar", "v3")]


async def test_a_failed_refresh_flips_the_connection_to_reauth_required(db, oauth):
    user_id = await add_user(db)
    connection_id = await _google(db, user_id)
    oauth.token = None
    service, connection = await google.authed_service(user_id, "gmail", "v1")
    assert service is None and connection.id == connection_id
    assert await _google_status(db, connection_id) == GoogleConnectionStatus.REAUTH_REQUIRED
    # ...after which the user simply has no active connection any more.
    assert await google.authed_service(user_id, "gmail", "v1") == (None, None)


# --- several Google accounts (W-012) ---------------------------------------------------------

async def _two_accounts(db):
    user_id = await add_user(db)
    now = datetime.now(UTC)
    work = await _google(db, user_id, subject="sub-w", email="me@work.test", connected_at=now)
    home = await _google(db, user_id, subject="sub-h", email="me@home.test", connected_at=now - timedelta(days=3))
    return user_id, home, work


async def test_the_earliest_connected_account_is_the_primary(db, oauth):
    user_id, home, work = await _two_accounts(db)
    assert [c.id for c in await google.active_connections(user_id)] == [home, work]
    _, connection = await google.authed_service(user_id, "gmail", "v1")
    assert connection.id == home


async def test_a_named_account_is_the_one_used_and_an_unknown_one_none(db, oauth):
    user_id, home, work = await _two_accounts(db)
    _, connection = await google.authed_service(user_id, "gmail", "v1", account="ME@Work.test")
    assert connection.id == work
    assert await google.authed_service(user_id, "gmail", "v1", account="gone@x.test") == (None, None)


async def test_reading_covers_every_account_that_works(db, oauth):
    user_id, home, work = await _two_accounts(db)
    services, broken = await google.authed_services(user_id, "calendar", "v3")
    assert [c.id for _, c in services] == [home, work] and broken is None


async def test_no_working_account_names_one_to_reconnect(db, oauth):
    user_id, home, _ = await _two_accounts(db)
    oauth.token = None
    services, broken = await google.authed_services(user_id, "gmail", "v1")
    assert services == [] and broken.id == home


async def test_which_account_a_draft_uses(db, oauth):
    user_id = await add_user(db)
    await _google(db, user_id, email="me@home.test")
    assert await google.account_to_use(user_id, "") == ("", None)            # one account: nothing to name
    await _google(db, user_id, subject="sub-2", email="me@work.test")
    assert await google.account_to_use(user_id, "") == ("me@home.test", None)   # several: the primary, named
    assert await google.account_to_use(user_id, "me@WORK.test") == ("me@work.test", None)
    account, problem = await google.account_to_use(user_id, "other@x.test")
    assert account == "" and "isn't connected to Wi (connected: me@home.test, me@work.test)" in problem


async def test_recording_a_refresh_failure_is_transition_only(db):
    user_id = await add_user(db)
    connection_id = await _google(db, user_id, status=GoogleConnectionStatus.REAUTH_REQUIRED)
    async with db.session() as session:
        before = (await session.get(GoogleConnection, connection_id)).updated_at
    await google._record_refresh_failure(connection_id)
    await google._record_refresh_failure(uuid.uuid4())   # a vanished row is ignored
    async with db.session() as session:
        row = await session.get(GoogleConnection, connection_id)
    assert row.status == GoogleConnectionStatus.REAUTH_REQUIRED and row.updated_at == before


# --- Google: connect / reconnect prompts ---------------------------------------------

async def test_the_connect_link_is_a_signed_token_for_this_user(db):
    user_id = uuid.uuid4()
    link = await google.build_connect_link(user_id)
    prefix, token = link.rsplit("/connect/whatsapp#", 1)   # the token is only ever in the #fragment
    assert not prefix.endswith("/") and "?" not in link
    assert verify_token("connect", token) == user_id


async def test_the_connect_button_goes_to_the_users_number(db, monkeypatch):
    user_id = await add_user(db, phone_number="+14155550123")
    fake = FakeWhatsApp("wamid.1")
    monkeypatch.setattr(google, "_whatsapp_client", fake)
    content, artifact = await google.not_connected_message(user_id, None)
    assert content.startswith("I just sent you a button")
    assert artifact == {"kind": google.CONNECT_ARTIFACT_KIND, "text": ""}   # the button is the whole reply
    (kind, (to, _body, button, url)), = fake.calls
    assert (kind, to, button) == ("cta_url", "14155550123", "Connect Google")
    path, token = url.split("#", 1)
    assert path.endswith("/connect/whatsapp") and verify_token("connect", token) == user_id


@pytest.mark.parametrize(("connection", "expected"), [
    (None, "You haven't connected your Google account yet - connect here: "),
    (SimpleNamespace(id="c"), "Your Google connection needs to be refreshed - reconnect here: "),
])
async def test_a_failed_button_send_falls_back_to_a_plain_link(db, monkeypatch, connection, expected):
    user_id = await add_user(db)
    monkeypatch.setattr(google, "_whatsapp_client", FakeWhatsApp(None))
    content, artifact = await google.not_connected_message(user_id, connection)
    assert content.startswith(expected) and "/connect/whatsapp#" in content
    assert artifact == {"kind": google.CONNECT_ARTIFACT_KIND, "text": content}


async def test_no_button_is_sent_without_a_phone_number(db, monkeypatch):
    user_id = await add_user(db, phone_number=None)
    fake = FakeWhatsApp(Sent("wamid.1"))
    monkeypatch.setattr(google, "_whatsapp_client", fake)
    assert await google.send_connect_prompt(user_id) is None
    assert await google.send_connect_prompt(uuid.uuid4()) is None   # no such user
    assert fake.calls == []


# --- Swiggy --------------------------------------------------------------------------

async def _swiggy(db, user_id, expires_in, access="old-access", refresh="old-refresh",
                  status=SwiggyConnectionStatus.ACTIVE):
    connection_id = uuid.uuid4()
    async with db.session() as session:
        session.add(SwiggyConnection(
            id=connection_id, user_id=user_id, status=status,
            encrypted_access_token=swiggy.encryption.encrypt({"access_token": access}),
            encrypted_refresh_token=swiggy.encryption.encrypt({"refresh_token": refresh}),
            access_token_expires_at=datetime.now(UTC) + expires_in,
        ))
    return connection_id


class FakeSwiggyOAuth:
    def __init__(self, tokens):
        self.tokens = tokens
        self.refreshed_with = []

    async def refresh_access_token(self, refresh_token):
        self.refreshed_with.append(refresh_token)
        return self.tokens


@pytest.fixture
def mcp_calls(monkeypatch):
    calls = []

    async def call_tool(server, tool_name, arguments, access_token, retryable=True):
        calls.append((server, tool_name, arguments, access_token, retryable))
        return {"ok": True}

    monkeypatch.setattr(swiggy, "_mcp_call_tool", call_tool)
    return calls


async def test_swiggy_not_connected(db):
    user_id = await add_user(db)
    assert await swiggy.authed_swiggy(user_id) == (None, None)


async def test_a_still_fresh_swiggy_token_is_used_without_refreshing(db, monkeypatch, mcp_calls):
    user_id = await add_user(db)
    await _swiggy(db, user_id, timedelta(hours=1))
    oauth = FakeSwiggyOAuth(tokens=None)
    monkeypatch.setattr(swiggy, "oauth_manager", oauth)
    call_tool, connection = await swiggy.authed_swiggy(user_id)
    assert await call_tool("food", "search_restaurants", {"q": "dosa"}, retryable=False) == {"ok": True}
    assert mcp_calls == [("food", "search_restaurants", {"q": "dosa"}, "old-access", False)]
    assert oauth.refreshed_with == []


async def test_a_token_about_to_expire_is_refreshed_and_the_rotated_tokens_saved(db, monkeypatch, mcp_calls):
    """Swiggy rotates its refresh token on every use: both new tokens must be
    stored, or the next refresh would replay a dead one."""
    user_id = await add_user(db)
    connection_id = await _swiggy(db, user_id, timedelta(minutes=2))   # inside the 5-minute buffer
    new_expiry = datetime.now(UTC) + timedelta(hours=1)
    oauth = FakeSwiggyOAuth(SimpleNamespace(access_token="new-access", refresh_token="new-refresh",
                                            expires_at=new_expiry))
    monkeypatch.setattr(swiggy, "oauth_manager", oauth)

    call_tool, _ = await swiggy.authed_swiggy(user_id)
    await call_tool("food", "get_cart", {})
    assert oauth.refreshed_with == ["old-refresh"]
    assert mcp_calls[-1][3] == "new-access"
    async with db.session() as session:
        row = await session.get(SwiggyConnection, connection_id)
    assert swiggy.encryption.decrypt(row.encrypted_access_token) == {"access_token": "new-access"}
    assert swiggy.encryption.decrypt(row.encrypted_refresh_token) == {"refresh_token": "new-refresh"}
    assert row.access_token_expires_at == new_expiry and row.last_token_refresh_at is not None


async def test_a_failed_swiggy_refresh_requires_reauth_once(db, monkeypatch):
    user_id = await add_user(db)
    connection_id = await _swiggy(db, user_id, timedelta(minutes=-10))
    monkeypatch.setattr(swiggy, "oauth_manager", FakeSwiggyOAuth(tokens=None))
    call_tool, connection = await swiggy.authed_swiggy(user_id)
    assert call_tool is None and connection.id == connection_id
    async with db.session() as session:
        assert (await session.get(SwiggyConnection, connection_id)).status == SwiggyConnectionStatus.REAUTH_REQUIRED
    await swiggy._record_refresh_failure(connection_id)   # already flagged: no-op
    await swiggy._record_refresh_failure(uuid.uuid4())    # vanished: no-op
    assert await swiggy.authed_swiggy(user_id) == (None, None)


async def test_swiggy_connect_and_reconnect_links(db):
    user_id = uuid.uuid4()
    first = await swiggy.not_connected_message(user_id, None)
    again = await swiggy.not_connected_message(user_id, SimpleNamespace(id="c"))
    assert first.startswith("You haven't connected your Swiggy account yet - connect here: ")
    assert again.startswith("Your Swiggy connection needs to be refreshed - reconnect here: ")
    token = first.rsplit("/connect/swiggy#", 1)[1]
    assert verify_token("connect_swiggy", token) == user_id
    assert verify_token("connect", token) is None   # not usable as a Google connect link


# --- LinkedIn ------------------------------------------------------------------------

async def test_no_linkedin_on_file(db):
    user_id = await add_user(db)
    assert await linkedin.get_stored_linkedin_context(user_id) is None
    assert await linkedin.get_stored_linkedin_context(uuid.uuid4()) is None


async def test_storing_a_profile_then_reading_it_back(db, monkeypatch):
    from wi_connectors.wi_linkedin import LinkedInProfile

    user_id = await add_user(db)

    async def lookup(url, *, user_id):
        return LinkedInProfile(
            linkedin_url=url, found=True, source="llm_search_v2", raw_snippet="raw",
            name="Asha Rao", headline="PM", work_experience=[{"title": "PM", "company": "Acme", "dates": "2020-"}],
            skills=["roadmaps"],
        )

    monkeypatch.setattr(linkedin, "lookup_linkedin_profile", lookup)
    profile = await linkedin.store_linkedin_profile(user_id, "https://linkedin.com/in/asha")
    assert profile.name == "Asha Rao"
    async with db.session() as session:
        user = await session.get(User, user_id)
    assert user.linkedin_url == "https://linkedin.com/in/asha" and user.linkedin_source == "llm_search_v2"
    assert await linkedin.get_stored_linkedin_context(user_id) == (
        "Name: Asha Rao\nHeadline: PM\nWork experience: PM at Acme (2020-)\nSkills: roadmaps")


async def test_storing_for_a_missing_user_raises(db, monkeypatch):
    from wi_connectors.wi_linkedin import LinkedInProfile

    async def lookup(url, *, user_id):
        return LinkedInProfile(linkedin_url=url, found=False, source="llm_search_v2")

    monkeypatch.setattr(linkedin, "lookup_linkedin_profile", lookup)
    with pytest.raises(LookupError):
        await linkedin.store_linkedin_profile(uuid.uuid4(), "https://linkedin.com/in/x")


async def test_linkedin_connect_template_and_its_fallback(db, monkeypatch):
    user_id = await add_user(db, phone_number="+919876543210")
    sent = FakeWhatsApp(Sent("wamid.1"))
    monkeypatch.setattr(linkedin, "_whatsapp_client", sent)
    assert await linkedin.send_linkedin_connect_prompt(user_id) == ""
    assert sent.calls == [("template", ("919876543210", "wi_linkedin_connect_v1", "en", [], None))]

    monkeypatch.setattr(linkedin, "_whatsapp_client", FakeWhatsApp(Rejected(400, "132001", "not approved", False)))
    assert await linkedin.send_linkedin_connect_prompt(user_id) is None
    assert linkedin.FIXED_CONNECT_URL in linkedin.linkedin_connect_fallback_text()

    no_phone = await add_user(db, phone_number=None)
    assert await linkedin.send_linkedin_connect_prompt(no_phone) is None


def test_linkedin_summary_formats_every_field():
    assert linkedin.linkedin_summary({}) is None
    text = linkedin.linkedin_summary({
        "name": "A", "location": "Pune", "summary": "Builder",
        "work_experience": [{"company": "Acme"}],
        "education": [{"degree": "BTech", "school": "IIT", "dates": "2010-14"}, {"school": "DPS"}],
    })
    assert text.splitlines() == [
        "Name: A", "Location: Pune", "Work experience: Acme", "Education: BTech, IIT (2010-14)",
        "Education: DPS", "Summary: Builder",
    ]


async def test_google_connection_query_returns_none_for_unknown_user(db):
    assert await google._load_active_connection(uuid.uuid4()) is None
    assert await swiggy._load_active_connection(uuid.uuid4()) is None
    async with db.session() as session:
        assert (await session.execute(select(GoogleConnection))).first() is None


def test_adding_another_google_account_is_understood():
    from wi_super_root.agent.connections.google_tool import resolve_provider
    for said in ("google", "Gmail", "my work gmail", "another google account", "second google-account", "google calendar"):
        assert resolve_provider(said) == "GOOGLE", said
    for said in ("outlook", "instagram", "my work email"):
        assert resolve_provider(said) is None, said
