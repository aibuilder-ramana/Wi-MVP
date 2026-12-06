"""user/timezone.py and the about_me tool against a real Postgres: the
stored zone and who may replace it (user > calendar > phone), the Google
Calendar lookup with its cache (a failure is not cached), and the phone-number
guess for accounts made before time zones were stored. Google is faked."""
import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio

from wi_common.db.models import GoogleConnection, User
from wi_super_root.agent.memory import user_attributes as tz
from wi_super_root.agent.tools.user import about_me_tool
from wi_super_root.tests._pg import add_user, bound_database, needs_db

pytestmark = needs_db


@pytest_asyncio.fixture
async def db():
    async with bound_database(GoogleConnection) as manager:
        yield manager


@pytest.fixture
def calendar(monkeypatch):
    """A fake Google Calendar whose events.list reports `zone`."""
    state = SimpleNamespace(zone="Europe/Berlin", connected=True, error=None, lookups=0)
    tz._calendar_cache.clear()

    class Events:
        def list(self, **kwargs):
            return self

        def execute(self):
            state.lookups += 1
            if state.error:
                raise state.error
            return {"timeZone": state.zone}

    async def authed(user_id, api, version):
        assert (api, version) == ("calendar", "v3")
        return (SimpleNamespace(events=lambda: Events()), object()) if state.connected else (None, None)

    monkeypatch.setattr(tz, "authed_service", authed)
    yield state
    tz._calendar_cache.clear()


async def _zone(db, user_id):
    async with db.session() as session:
        user = await session.get(User, user_id)
    return user.timezone, user.timezone_source


async def test_a_user_chosen_zone_wins_and_is_never_overwritten(db, calendar):
    user_id = await add_user(db, timezone="Asia/Tokyo", timezone_source="user")
    assert await tz.resolve_timezone(user_id, "+919876543210") == ("Asia/Tokyo", "user")
    assert await tz.sync_calendar_timezone(user_id) is None
    assert await _zone(db, user_id) == ("Asia/Tokyo", "user")
    assert calendar.lookups == 1   # sync looked, but did not save


async def test_the_calendars_zone_replaces_a_phone_guess(db, calendar):
    user_id = await add_user(db, timezone="Asia/Kolkata", timezone_source="phone")
    assert await tz.resolve_timezone(user_id, "+919876543210") == ("Europe/Berlin", "calendar")
    assert await _zone(db, user_id) == ("Europe/Berlin", "calendar")


async def test_connecting_google_stores_the_calendar_zone(db, calendar):
    user_id = await add_user(db)
    assert await tz.sync_calendar_timezone(user_id) == "Europe/Berlin"
    assert await tz.stored_timezone(user_id) == "Europe/Berlin"


async def test_the_calendar_lookup_is_cached_unless_fresh(db, calendar):
    user_id = await add_user(db)
    await tz.calendar_timezone(user_id)
    await tz.calendar_timezone(user_id)
    assert calendar.lookups == 1
    await tz.calendar_timezone(user_id, fresh=True)
    assert calendar.lookups == 2


async def test_a_failed_calendar_lookup_is_not_cached(db, calendar):
    user_id = await add_user(db)
    calendar.error = RuntimeError("403")
    assert await tz.calendar_timezone(user_id) is None
    calendar.error = None
    assert await tz.calendar_timezone(user_id) == "Europe/Berlin"
    assert calendar.lookups == 2


async def test_an_invalid_calendar_zone_is_ignored(db, calendar):
    user_id = await add_user(db)
    calendar.zone = "Mars/Olympus_Mons"
    assert await tz.calendar_timezone(user_id) is None


async def test_without_google_a_stored_zone_is_kept(db, calendar):
    calendar.connected = False
    user_id = await add_user(db, timezone="Asia/Kolkata", timezone_source="phone")
    assert await tz.resolve_timezone(user_id, None) == ("Asia/Kolkata", "phone")


async def test_an_old_account_gets_its_zone_from_the_phone_number(db, calendar):
    calendar.connected = False
    user_id = await add_user(db)
    assert await tz.resolve_timezone(user_id, "919876543210") == ("Asia/Kolkata", "phone")
    assert await _zone(db, user_id) == ("Asia/Kolkata", "phone")


async def test_a_multi_zone_country_stays_unknown(db, calendar):
    calendar.connected = False
    user_id = await add_user(db)
    assert await tz.resolve_timezone(user_id, "14155550123") == (None, "unknown")


async def test_an_invalid_stored_zone_counts_as_none(db):
    user_id = await add_user(db, timezone="Not/AZone", timezone_source="user")
    assert await tz.stored_timezone(user_id) is None
    assert await tz.stored_timezone(uuid.uuid4()) is None
    assert await tz.save_timezone(uuid.uuid4(), "Asia/Tokyo") is False


async def test_about_me_reads_the_account(db, calendar):
    calendar.connected = False
    user_id = await add_user(db, name="Asha", timezone="Asia/Kolkata", timezone_source="user")
    async with db.session() as session:
        session.add(GoogleConnection(user_id=user_id, google_subject_id="s", google_email="asha@example.test",
                                     encrypted_refresh_token="e",
                                     granted_scopes=["https://www.googleapis.com/auth/gmail.send"]))
    text = await about_me_tool.about_me.coroutine(config={"configurable": {"user_id": str(user_id)}})
    assert "Name: Asha" in text and "Time zone: Asia/Kolkata (set by the user)" in text
    assert "Connected Google account: asha@example.test (Gmail)" in text
    assert await about_me_tool.about_me.coroutine(config={"configurable": {"user_id": uuid.uuid4()}}) == (
        "No account found for this user.")
