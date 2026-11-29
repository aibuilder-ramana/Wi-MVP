"""End to end through the real LangGraph machinery: a scripted model calls
the real manage_reminders tool, which hits the real wi_nudges service and
Postgres; the reply is read back the way the pipeline reads it. Needs
NUDGES_TEST_DATABASE_URL (a disposable Postgres)."""
import os
import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest
import pytest_asyncio
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.prebuilt import create_react_agent
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.config import get_settings
from wi_super_root.agent.graph import reply_from_result
from wi_super_root.agent.tools.reminders.reminders_tool import manage_reminders

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
if TEST_URL:
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # these tests TRUNCATE - never a real database
pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def tool_call(call_id="1", **args):
    return {"name": "manage_reminders", "args": args, "id": call_id}


@pytest_asyncio.fixture
async def user():
    from wi_common.db.models import (
        Base,
        GoogleConnection,
        InboundMessage,
        Nudge,
        NudgeAuditEvent,
        NudgeDeliveryAttempt,
        NudgeListSnapshot,
        NudgeOccurrence,
        NudgeOperation,
        NudgePreference,
        NudgeRuntimeFlag,
        PendingAgentAction,
        User,
    )
    from wi_common.db.session import db_manager

    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    tables = [User, GoogleConnection, PendingAgentAction, InboundMessage, Nudge, NudgeOccurrence,
              NudgeOperation, NudgeDeliveryAttempt, NudgeAuditEvent, NudgeListSnapshot, NudgePreference, NudgeRuntimeFlag]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        await conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    flags = get_settings().feature_flags
    saved = (flags.nudges_plumbing_enabled, flags.nudges_enabled, flags.nudges_allowlist)
    flags.nudges_plumbing_enabled, flags.nudges_enabled, flags.nudges_allowlist = True, True, "14155550123"

    user_id = uuid.uuid4()
    async with db_manager.session() as session:
        session.add(User(id=user_id, phone_number="+14155550123", preferences={}, invite_code="e2e",
                         timezone="America/Los_Angeles", timezone_source="user"))
        await session.flush()
        session.add(NudgePreference(user_id=user_id,
                                    opted_in_at=datetime.now(UTC), privacy_mode="detailed"))
    yield db_manager, user_id
    flags.nudges_plumbing_enabled, flags.nudges_enabled, flags.nudges_allowlist = saved
    db_manager._engine, db_manager._session_factory = previous
    await engine.dispose()


async def run_agent(user_id, script, message_id, question="remind me"):
    graph = create_react_agent(ScriptedModel(messages=iter(script)), [manage_reminders])
    result = await graph.ainvoke(
        {"messages": [("user", question)]},
        config={"configurable": {"user_id": user_id, "from_number": "14155550123", "inbound_message_id": message_id}},
    )
    return reply_from_result(result)


async def nudge_count(db):
    from wi_common.db.models import Nudge
    async with db.session() as session:
        return (await session.execute(select(func.count()).select_from(Nudge))).scalar_one()


async def test_a_reminder_is_created_and_confirmed_with_the_exact_time(user):
    db, user_id = user
    script = [AIMessage("", tool_calls=[tool_call(action="create", request="remind me to call mom in 2 hours",
                                                  title="call Mom", when_text="in 2 hours")]),
              AIMessage("I SET IT FOR 5PM (a model rewrite that must never be sent)")]
    reply = await run_agent(user_id, script, "wamid.E2E1")
    assert len(reply.messages) == 1 and reply.messages[0].text.startswith("Reminder set - I'll remind you about \"call Mom\"")
    assert "I SET IT" not in reply.text
    from wi_common.db.models import NudgeOccurrence
    async with db.session() as session:
        occurrence = (await session.execute(select(NudgeOccurrence))).scalar_one()
    expected = datetime.now(UTC) + timedelta(hours=2)
    assert abs((occurrence.due_at - expected).total_seconds()) < 120 and occurrence.state == "SCHEDULED"


async def test_a_redelivered_message_after_a_restart_creates_one_reminder(user):
    db, user_id = user
    def script():
        return [AIMessage("", tool_calls=[tool_call(action="create", request="remind me", title="pay rent", when_text="tomorrow at 9am")])]
    first = await run_agent(user_id, script(), "wamid.REDELIVERED")
    second = await run_agent(user_id, script(), "wamid.REDELIVERED")
    assert first.text == second.text and await nudge_count(db) == 1


async def test_two_reminders_in_one_message_give_two_replies_and_two_reminders(user):
    db, user_id = user
    script = [AIMessage("", tool_calls=[
        tool_call("1", action="create", request="x", title="call Mom", when_text="tomorrow at 3pm"),
        tool_call("2", action="create", request="x", title="pay rent", when_text="friday at 9am"),
    ])]
    reply = await run_agent(user_id, script, "wamid.TWO")
    assert len(reply.messages) == 2 and await nudge_count(db) == 2
    assert {"call Mom" in reply.messages[0].text or "call Mom" in reply.messages[1].text,
            "pay rent" in reply.messages[0].text or "pay rent" in reply.messages[1].text} == {True}


async def test_a_cancel_question_comes_back_with_tappable_buttons(user):
    db, user_id = user
    await run_agent(user_id, [AIMessage("", tool_calls=[tool_call(action="create", request="x", title="call Mom", when_text="tomorrow at 3pm")])], "wamid.C1")
    reply = await run_agent(user_id, [AIMessage("", tool_calls=[tool_call(action="cancel", request="cancel call mom", target_text="Mom")])], "wamid.C2")
    assert [b["title"] for b in reply.messages[0].buttons] == ["Yes, cancel", "Keep it"]
    assert reply.messages[0].text.startswith('Cancel "call Mom"')


async def test_an_unparseable_time_asks_instead_of_saving(user):
    db, user_id = user
    reply = await run_agent(user_id, [AIMessage("", tool_calls=[tool_call(action="create", request="x", title="x", when_text="whenever")])], "wamid.U1")
    assert "couldn't work out" in reply.text and await nudge_count(db) == 0
