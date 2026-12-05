"""WhatsApp-first signup (onboarding/): a brand-new number's first message
creates the account through confirm_signup, against a real Postgres - the
welcome template (or its plain-text fallback), the signup cap, the profile
name, a racing duplicate signup - and handle_presignup relays the tool's own
return value rather than whatever the model says after it. The chat model and
Meta are faked."""
from types import SimpleNamespace

import pytest
import pytest_asyncio
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.prebuilt import create_react_agent
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from wi_common.db.models import User
from wi_meta import Sent, Unknown
from wi_super_root import onboarding
from wi_super_root.onboarding import presignup_graph as pg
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
    monkeypatch.setattr(pg, "_whatsapp_client", fake)
    return fake


@pytest.fixture
def cap(monkeypatch):
    settings = SimpleNamespace(app=SimpleNamespace(max_users=100))
    monkeypatch.setattr(pg, "get_data_access_settings", lambda: settings)
    return settings.app


async def _signup(phone=PHONE, profile_name=None):
    return await pg.confirm_signup.ainvoke(
        {}, config={"configurable": {"from_number": phone, "profile_name": profile_name}})


async def _users(db):
    async with db.session() as session:
        return (await session.execute(select(User))).scalars().all()


@needs_db
async def test_signup_creates_the_account_and_sends_the_welcome_template(db, whatsapp, cap):
    assert await _signup("+" + PHONE, profile_name="Asha") == ""   # the template is the whole reply
    user, = await _users(db)
    assert user.name == "Asha" and user.phone_number.endswith(PHONE)
    assert whatsapp.calls == [(PHONE, "wi_welcome_v1", "en", [], pg._WELCOME_BUTTON_PAYLOADS)]


@needs_db
async def test_a_failed_welcome_template_falls_back_to_plain_text(db, whatsapp, cap):
    whatsapp.result = Unknown("timeout")
    assert await _signup(profile_name="Asha") == pg._welcome_message_fallback("Asha")
    assert await _signup("14155550999") == (
        "You're all set! 🎉 Ask me anything - I'll let you know if I need you to connect Gmail or Calendar for something.")
    assert len(await _users(db)) == 2


@needs_db
async def test_no_account_is_created_once_the_cap_is_reached(db, whatsapp, cap):
    await add_user(db, phone_number="+14155550001")
    cap.max_users = 1
    assert await _signup() == "Wi is full right now - check back soon."
    assert len(await _users(db)) == 1 and whatsapp.calls == []


@needs_db
async def test_signing_up_an_existing_number_reuses_the_account(db, whatsapp, cap):
    user_id = await add_user(db, phone_number="+" + PHONE)
    await _signup(PHONE)
    users = await _users(db)
    assert [u.id for u in users] == [user_id]


@needs_db
async def test_a_racing_duplicate_signup_gets_the_fallback_and_no_second_template(db, whatsapp, cap, monkeypatch):
    async def racing(session, phone):
        raise IntegrityError("INSERT", {}, Exception("duplicate key"))

    monkeypatch.setattr(pg, "find_or_create_user_by_phone", racing)
    assert await _signup(profile_name="Asha") == pg._welcome_message_fallback("Asha")
    assert whatsapp.calls == []


# --- handle_presignup ----------------------------------------------------------------

class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def presignup_graph(monkeypatch):
    def install(*replies):
        graph = create_react_agent(ScriptedModel(messages=iter(replies)), [_fake_signup],
                                   state_schema=pg.PresignupState, checkpointer=InMemorySaver())
        monkeypatch.setattr(pg, "_presignup_graph", graph)
    return install


@tool
def _fake_signup() -> str:
    """Stands in for confirm_signup."""
    return ""


async def test_the_tools_own_empty_reply_is_relayed_not_the_models_text(presignup_graph):
    presignup_graph(
        AIMessage("", tool_calls=[{"name": "_fake_signup", "args": {}, "id": "1"}]),
        AIMessage("Welcome aboard!"),   # must NOT be sent - the template already went out
    )
    assert await onboarding.handle_presignup(PHONE, "hi", "Asha") == ""


async def test_without_a_tool_call_the_models_text_is_relayed(presignup_graph):
    presignup_graph(AIMessage("Hello!"))
    assert await onboarding.handle_presignup(PHONE, "hi", None) == "Hello!"


def test_the_presignup_graph_is_built_once(monkeypatch):
    built = []
    monkeypatch.setattr(pg, "_presignup_graph", None)
    monkeypatch.setattr(pg, "build_presignup_graph", lambda: built.append(1) or object())
    first = pg.get_presignup_graph()
    assert pg.get_presignup_graph() is first and built == [1]


def test_building_the_presignup_graph_uses_the_shared_checkpointer(monkeypatch):
    saver = InMemorySaver()
    monkeypatch.setattr(pg, "build_chat_model", lambda: ScriptedModel(messages=iter([])))
    monkeypatch.setattr(pg, "get_checkpointer", lambda: saver)
    graph = pg.build_presignup_graph()
    assert graph.checkpointer is saver
