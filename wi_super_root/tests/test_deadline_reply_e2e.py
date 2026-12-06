"""The incident transcript, end to end through the real yes/no tools, the real
service and a real database: a demo-flagged account is mid-conversation about Diwali,
Wi has asked about a payment deadline, and the user says "yes". The one yes/no step
(agent/reply/router.py) names the suggestion; waiting/drafts.carry_out answers it."""
import os
import uuid
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_super_root.whatsapp import webhook as hook

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
if TEST_URL:
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)
pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")

PHONE = "16509067224"


@pytest_asyncio.fixture
async def world(monkeypatch):
    from wi_common.config import get_settings
    from wi_common.db.models import (
        Base,
        DeadlineIntakeStat,
        DeadlineSuggestion,
        GoogleConnection,
        InboundMessage,
        Nudge,
        NudgeAuditEvent,
        NudgeListSnapshot,
        NudgeOccurrence,
        NudgeOperation,
        NudgePreference,
        PendingAgentAction,
        User,
    )
    from wi_common.db.session import db_manager

    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    tables = [User, GoogleConnection, PendingAgentAction, InboundMessage, Nudge, NudgeOccurrence, NudgeOperation,
              NudgeAuditEvent, NudgeListSnapshot, NudgePreference, DeadlineSuggestion, DeadlineIntakeStat]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        await conn.execute(text("TRUNCATE users, deadline_intake_stats RESTART IDENTITY CASCADE"))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(get_settings().feature_flags, "nudges_plumbing_enabled", True)

    now = datetime.now(UTC)
    user_id = uuid.uuid4()
    suggestion_id = uuid.uuid4()
    pending_id = uuid.uuid4()
    async with db_manager.session() as session:
        session.add(User(id=user_id, phone_number="+" + PHONE, preferences={}, invite_code="e2e",
                         timezone="America/New_York", timezone_source="user"))
        await session.flush()
        session.add(NudgePreference(user_id=user_id,
                                    opted_in_at=now, last_inbound_at=now, privacy_mode="detailed"))
        session.add(GoogleConnection(                                    # the demo-cloned identity that used to get the question dropped
            user_id=user_id, google_subject_id="demo", google_email="demo@example.com", encrypted_refresh_token="x",
            granted_scopes=[], is_demo=True,
        ))
        due = (now + timedelta(days=4)).date()
        session.add(DeadlineSuggestion(
            id=suggestion_id, user_id=user_id, source_type="GMAIL_MESSAGE", source_id=uuid.uuid4(), kind="payment",
            due_date=due, status="OPEN", delivery_state="SENT", tz="America/New_York", sender_domain="acme.com",
            sender_display="Acme", evidence="Payment due", amount_text="$84.20", expires_at=now + timedelta(hours=23),
            remind_at=now + timedelta(days=3), pending_action_id=pending_id, attempt_count=1,
        ))
        session.add(PendingAgentAction(
            id=pending_id, user_id=user_id, kind="nudge_deadline_suggestion", status="PENDING",
            payload={"suggestion_id": str(suggestion_id), "label": "reminder", "question": "q"},
            expires_at=now + timedelta(hours=23),
        ))

    sent, agent_calls, recorded = [], [], []

    async def get_user(phone):
        async with db_manager.session() as session:
            return (await session.execute(select(User).where(User.phone_number == "+" + phone))).scalar_one_or_none()

    async def noop(*args, **kwargs):
        return None

    async def send(send_fn, send_buttons_fn, from_number, reply, confirm_fn=None):
        sent.append(reply.messages[0].text)

    async def agent(from_number, body, send_fn, **kwargs):
        agent_calls.append(body)

    async def record(user_id_, from_number, reply_text):
        recorded.append(reply_text)

    monkeypatch.setattr(hook, "get_user_by_phone", get_user)
    monkeypatch.setattr(hook, "touch_nudge_window", noop)
    monkeypatch.setattr(hook, "send_pending_nudge_disclosures", noop)
    monkeypatch.setattr(hook, "send_agent_reply", send)
    monkeypatch.setattr(hook, "_answer_via_agent", agent)
    monkeypatch.setattr(hook, "record_assistant_message", record)
    yield SimpleNamespace(db=db_manager, user_id=user_id, suggestion_id=suggestion_id, sent=sent, agent_calls=agent_calls, recorded=recorded)
    db_manager._engine, db_manager._session_factory = previous
    await engine.dispose()


def _config(world, wamid):
    return {"configurable": {"user_id": world.user_id, "from_number": PHONE, "inbound_message_id": wamid}}


async def _item(world):
    from wi_super_root.agent.waiting import store as pending

    [item] = await pending.waiting(world.user_id)
    assert item.kind == "nudge_deadline_suggestion"
    return pending.ref(item)


async def test_yes_to_a_deadline_question_creates_the_reminder_and_confirms_for_a_demo_flagged_account(world):
    from wi_common.db.models import DeadlineSuggestion, Nudge, PendingAgentAction
    from wi_super_root.agent.waiting import drafts as tools

    text, artifact = await tools.carry_out(config=_config(world, "wamid.in.1"), item=await _item(world))

    assert text.startswith("Done. I'll remind you") and artifact["text"] == text      # sent exactly as returned
    async with world.db.session() as session:
        nudges = list((await session.execute(select(Nudge))).scalars().all())
        suggestion = await session.get(DeadlineSuggestion, world.suggestion_id)
        pending = (await session.execute(select(PendingAgentAction))).scalars().one()
    assert [(n.source, n.privacy_mode) for n in nudges] == [("deadline_email", "private")]
    assert suggestion.status == "ACCEPTED" and suggestion.nudge_id == nudges[0].id and pending.status.value == "EXECUTED"


async def test_a_replayed_yes_does_not_create_a_second_reminder(world):
    from wi_common.db.models import Nudge
    from wi_nudges import service
    from wi_super_root.agent.waiting import store as pending

    [item] = await pending.waiting(world.user_id)
    first = await service.answer_pending(world.user_id, PHONE, "wamid.in.1", item.id, "y")
    again = await service.answer_pending(world.user_id, PHONE, "wamid.in.1", item.id, "y")   # Meta re-sent it
    async with world.db.session() as session:
        assert len(list((await session.execute(select(Nudge))).scalars().all())) == 1
    assert first.text == again.text


async def test_no_skips_it_without_a_reminder(world):
    from wi_common.db.models import DeadlineSuggestion, Nudge
    from wi_super_root.agent.waiting import drafts as tools

    await _item(world)
    text, _ = await tools.cancel(config=_config(world, "wamid.in.3"))
    async with world.db.session() as session:
        assert list((await session.execute(select(Nudge))).scalars().all()) == []
        assert (await session.get(DeadlineSuggestion, world.suggestion_id)).status == "DECLINED"
    assert text


def test_suggestions_are_turned_off_and_on_by_a_typed_setting_not_words():
    """"stop suggesting promises" is the agent's call: manage_reminders with
    setting promises_off - nothing in wi_nudges matches the words."""
    from wi_nudges import service
    from wi_nudges.schemas import NudgeCommand

    assert not hasattr(service, "is_suggestion_toggle")
    assert NudgeCommand(action="settings", request="stop suggesting promises", setting="promises_off").setting == "promises_off"
