"""WhatsApp-first signup (onboarding/signup.py), against a real Postgres: a
brand-new number's first message creates the account with its WhatsApp
name and gets the welcome template (or its plain-text fallback); the signup
cap; an existing number; two first messages racing. Plain code - no model.
Meta is faked."""
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from wi_common.db.models import User
from wi_meta import Sent, Unknown
from wi_super_root.onboarding import signup as su
from wi_super_root.tests._pg import add_user, bound_database, needs_db

PHONE = "14155550123"


@pytest_asyncio.fixture
async def db():
    async with bound_database() as manager:
        yield manager


class FakeWhatsApp:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def send_template(self, *args):
        self.calls.append(args)
        return self.result


@pytest.fixture
def whatsapp(monkeypatch):
    fake = FakeWhatsApp(Sent("wamid.welcome"))
    monkeypatch.setattr(su, "_whatsapp_client", fake)
    return fake


@pytest.fixture
def cap(monkeypatch):
    settings = SimpleNamespace(app=SimpleNamespace(max_users=100))
    monkeypatch.setattr(su, "get_data_access_settings", lambda: settings)
    return settings.app


async def _users(db):
    async with db.session() as session:
        return (await session.execute(select(User))).scalars().all()


@needs_db
async def test_signup_creates_the_account_and_sends_the_welcome_template(db, whatsapp, cap):
    assert await su.sign_up("+" + PHONE, "Asha") == su.Signup(created=True, welcome="")   # the template went out
    user, = await _users(db)
    assert user.name == "Asha" and user.phone_number.endswith(PHONE)
    assert whatsapp.calls == [(PHONE, "wi_welcome_v1", "en", [], su.WELCOME_BUTTON_PAYLOADS)]


@needs_db
async def test_a_failed_welcome_template_falls_back_to_plain_text(db, whatsapp, cap):
    whatsapp.result = Unknown("timeout")
    assert await su.sign_up(PHONE, "Asha") == su.Signup(created=True, welcome=su.welcome_fallback("Asha"))
    assert (await su.sign_up("14155550999", None)).welcome == (
        "You're all set! 🎉 Ask me anything - I'll let you know if I need you to connect Gmail or Calendar for something.")
    assert len(await _users(db)) == 2


@needs_db
async def test_no_account_is_created_once_the_cap_is_reached(db, whatsapp, cap):
    await add_user(db, phone_number="+14155550001")
    cap.max_users = 1
    assert await su.sign_up(PHONE, None) == su.Signup(created=False, welcome=su.FULL_MESSAGE)
    assert len(await _users(db)) == 1 and whatsapp.calls == []


@needs_db
async def test_signing_up_an_existing_number_reuses_the_account(db, whatsapp, cap):
    user_id = await add_user(db, phone_number="+" + PHONE)
    assert (await su.sign_up(PHONE, None)).created
    assert [u.id for u in await _users(db)] == [user_id]


@needs_db
async def test_a_racing_duplicate_signup_uses_the_winners_account_and_sends_no_second_welcome(db, whatsapp, cap,
                                                                                             monkeypatch):
    async def racing(session, phone):
        raise IntegrityError("INSERT", {}, Exception("duplicate key"))

    monkeypatch.setattr(su, "find_or_create_user_by_phone", racing)
    assert await su.sign_up(PHONE, "Asha") == su.Signup(created=True, welcome="")
    assert whatsapp.calls == []


def test_the_welcome_buttons_have_a_query_each():
    assert list(su.WELCOME_BUTTON_QUERIES) == su.WELCOME_BUTTON_PAYLOADS
