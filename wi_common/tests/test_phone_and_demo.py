"""Phone-number normalization/matching (wi_common/utils/phone.py), the demo
account checks (wi_common/utils/demo.py) and DatabaseManager's session
(wi_common/db/session.py).

The pure tests always run. The DB tests need a real Postgres (the phone
lookup uses regexp_replace) and skip unless NUDGES_TEST_DATABASE_URL points
at a disposable database - CI sets it. They TRUNCATE users.
"""
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.utils import phone as phone_utils
from wi_common.utils.phone import national_number, normalize_phone_number, phone_digits

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")


# ------------------------------------------------------------ pure helpers

@pytest.mark.parametrize("raw,expected", [
    ("918307952536", "+918307952536"),            # Meta webhook: bare digits
    ("whatsapp:+14155550123", "+14155550123"),    # Twilio wire format
    ("+91 83079-52536", "+918307952536"),         # typed into a form
    ("  (415) 555-0123  ", "+4155550123"),
    ("++14155550123", "+14155550123"),
])
def test_normalize_produces_e164(raw, expected):
    assert normalize_phone_number(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "whatsapp:", "abc", "+--"])
def test_normalize_rejects_input_without_digits(raw):
    with pytest.raises(ValueError, match="must contain digits"):
        normalize_phone_number(raw)


def test_normalize_rejects_too_short_numbers():
    with pytest.raises(ValueError, match="at least 10 digits"):
        normalize_phone_number("555-0123")


@pytest.mark.parametrize("raw,expected", [
    ("+918307952536", "8307952536"),
    ("8307952536", "8307952536"),
    ("+91 83079-52536", "8307952536"),
    ("12345", "12345"),
    ("", ""),
])
def test_national_number_keeps_the_last_ten_digits(raw, expected):
    assert national_number(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("+91 83079-52536", "918307952536"),
    ("whatsapp:+14155550123", "14155550123"),
    ("918307952536", "918307952536"),
])
def test_phone_digits_keeps_the_country_code(raw, expected):
    assert phone_digits(raw) == expected


@pytest.mark.asyncio
async def test_a_number_with_no_digits_matches_nobody_without_querying():
    class NoQuery:
        async def execute(self, *args, **kwargs):
            raise AssertionError("must not query")

    assert await phone_utils.find_user_by_phone(NoQuery(), "no digits") is None


@pytest.mark.asyncio
async def test_invite_code_generation_gives_up_after_five_collisions(monkeypatch):
    tries = []

    async def always_taken(session, code):
        tries.append(code)
        return object()

    monkeypatch.setattr(phone_utils, "find_user_by_invite_code", always_taken)
    with pytest.raises(RuntimeError, match="unique invite code"):
        await phone_utils.generate_unique_invite_code(None)
    assert len(tries) == 5
    assert all(len(code) == 8 for code in tries)


# ---------------------------------------------------- DatabaseManager unit

class _FakeSession:
    def __init__(self):
        self.events = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        self.events.append("commit")

    async def rollback(self):
        self.events.append("rollback")

    async def close(self):
        self.events.append("close")


@pytest.fixture
def fake_manager():
    from wi_common.db.session import DatabaseManager

    manager = DatabaseManager()
    session = _FakeSession()
    manager._session_factory = lambda: session
    return manager, session


@pytest.mark.asyncio
async def test_session_commits_on_success(fake_manager):
    manager, session = fake_manager
    async with manager.session() as opened:
        assert opened is session
    assert session.events == ["commit", "close"]


@pytest.mark.asyncio
async def test_session_rolls_back_and_reraises_on_error(fake_manager):
    manager, session = fake_manager
    with pytest.raises(KeyError):
        async with manager.session():
            raise KeyError("boom")
    assert session.events == ["rollback", "close"]


@pytest.mark.asyncio
async def test_get_db_yields_a_committed_session(fake_manager, monkeypatch):
    from wi_common.db import session as session_module

    manager, session = fake_manager
    monkeypatch.setattr(session_module, "db_manager", manager)
    generator = session_module.get_db()
    assert await generator.__anext__() is session
    with pytest.raises(StopAsyncIteration):
        await generator.__anext__()
    assert session.events == ["commit", "close"]


@pytest.mark.asyncio
async def test_engine_is_built_lazily_once_and_hides_bound_parameters():
    from wi_common.db.session import DatabaseManager

    manager = DatabaseManager()
    assert manager._engine is None
    engine = manager.engine
    assert manager.engine is engine
    assert engine.sync_engine.hide_parameters is True
    assert manager.session_factory is manager.session_factory
    await manager.close()
    assert manager._engine is None and manager._session_factory is None
    await manager.close()  # closing twice is harmless


# ------------------------------------------------------------ DB-backed

needs_db = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest_asyncio.fixture
async def db():
    from wi_common.db.models import Base, GoogleConnection, User
    from wi_common.db.session import db_manager
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)  # this fixture TRUNCATEs users
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[User.__table__, GoogleConnection.__table__]))
        await conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    yield db_manager
    db_manager._engine, db_manager._session_factory = previous
    await engine.dispose()


async def _add_user(db, phone, status=None, invite_code=None):
    from wi_common.db.models import User, UserStatus

    async with db.session() as session:
        user = User(phone_number=phone, invite_code=invite_code or uuid.uuid4().hex[:8], status=status or UserStatus.ACTIVE)
        session.add(user)
        await session.flush()
        return user.id


async def _add_connection(db, user_id, *, is_demo=False, status=None):
    from wi_common.db.models import GoogleConnection, GoogleConnectionStatus

    async with db.session() as session:
        session.add(GoogleConnection(
            user_id=user_id, google_subject_id=uuid.uuid4().hex, google_email="a@example.com",
            encrypted_refresh_token="x", granted_scopes=[], is_demo=is_demo,
            status=status or GoogleConnectionStatus.ACTIVE,
        ))


@needs_db
@pytest.mark.asyncio
@pytest.mark.parametrize("stored,incoming", [
    ("+918307952536", "918307952536"),       # stored E.164, Meta sends bare digits
    ("+91 83079-52536", "+918307952536"),    # stored with formatting
    ("+918307952536", "whatsapp:+918307952536"),  # wire-format prefix
])
async def test_phone_lookup_ignores_formatting(db, stored, incoming):
    user_id = await _add_user(db, stored)
    async with db.session() as session:
        found = await phone_utils.find_user_by_phone(session, incoming)
    assert found is not None and found.id == user_id


@needs_db
@pytest.mark.asyncio
@pytest.mark.parametrize("victim,attacker", [
    ("+919876543210", "+19876543210"),   # same last ten digits, India vs US
    ("+919876543210", "+449876543210"),  # India vs UK
    ("+14155550123", "+914155550123"),   # US vs India
])
async def test_a_number_from_another_country_never_finds_the_account(db, victim, attacker):
    await _add_user(db, victim)
    async with db.session() as session:
        assert await phone_utils.find_user_by_phone(session, attacker) is None


@needs_db
@pytest.mark.asyncio
async def test_signing_in_from_another_country_creates_a_separate_account(db):
    victim_id = await _add_user(db, "+919876543210")
    async with db.session() as session:
        user = await phone_utils.find_or_create_user_by_phone(session, "+19876543210")
        assert user.id != victim_id and user.phone_number == "+19876543210"


@needs_db
@pytest.mark.asyncio
async def test_a_stored_number_without_country_code_no_longer_matches(db):
    # Such rows have to be fixed by hand: guessing the country is what let
    # numbers from two countries share an account.
    await _add_user(db, "8307952536")
    async with db.session() as session:
        assert await phone_utils.find_user_by_phone(session, "+918307952536") is None


@needs_db
@pytest.mark.asyncio
async def test_phone_lookup_misses_a_different_number(db):
    await _add_user(db, "+918307952536")
    async with db.session() as session:
        assert await phone_utils.find_user_by_phone(session, "+918307952537") is None


@needs_db
@pytest.mark.asyncio
async def test_find_or_create_reuses_an_existing_user(db):
    user_id = await _add_user(db, "+14155550123")
    async with db.session() as session:
        user = await phone_utils.find_or_create_user_by_phone(session, "+1 (415) 555-0123")
    assert user.id == user_id


@needs_db
@pytest.mark.asyncio
async def test_find_or_create_creates_a_user_with_a_timezone_and_inviter(db):
    inviter = await _add_user(db, "+14155550100")
    async with db.session() as session:
        user = await phone_utils.find_or_create_user_by_phone(session, "918307952536", invited_by_id=inviter)
        assert user.phone_number == "+918307952536"
        assert len(user.invite_code) == 8
        assert user.invited_by_id == inviter
        assert (user.timezone, user.timezone_source) == ("Asia/Kolkata", "phone")
    async with db.session() as session:
        assert (await phone_utils.find_user_by_invite_code(session, user.invite_code)).id == user.id


@needs_db
@pytest.mark.asyncio
async def test_find_or_create_rejects_a_bad_number_before_touching_the_db(db):
    async with db.session() as session:
        with pytest.raises(ValueError):
            await phone_utils.find_or_create_user_by_phone(session, "12")


@needs_db
@pytest.mark.asyncio
async def test_count_active_users_excludes_deleted_accounts(db):
    from wi_common.db.models import UserStatus

    await _add_user(db, "+14155550001")
    await _add_user(db, "+14155550002", status=UserStatus.SUSPENDED)
    await _add_user(db, "+14155550003", status=UserStatus.DELETED)
    async with db.session() as session:
        assert await phone_utils.count_active_users(session) == 2


@needs_db
@pytest.mark.asyncio
async def test_demo_and_connected_checks(db):
    from wi_common.db.models import GoogleConnectionStatus
    from wi_common.utils import demo

    nobody = await _add_user(db, "+14155550010")
    real = await _add_user(db, "+14155550011")
    demo_user = await _add_user(db, "+14155550012")
    lapsed_demo = await _add_user(db, "+14155550013")
    await _add_connection(db, real)
    await _add_connection(db, demo_user, is_demo=True)
    await _add_connection(db, lapsed_demo, is_demo=True, status=GoogleConnectionStatus.REAUTH_REQUIRED)

    assert [await demo.has_connected_google(u) for u in (nobody, real, demo_user, lapsed_demo)] == [False, True, True, False]
    assert [await demo.is_demo_user(u) for u in (nobody, real, demo_user, lapsed_demo)] == [False, False, True, False]

