"""Undo for email (agent/waiting/undo_send.py), against a real Postgres: a
yes queues the email with [Undo]; Undo before the window ends means it is
never sent; after it, it is sent exactly once - by the timer or, after a
restart, by the sweep - and a late Undo is told it's too late."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.google.permissions import GMAIL_SEND_SCOPE
from wi_super_root.agent.tools.google import email_tool
from wi_super_root.agent.tools.google.requests import EMAIL_UNKNOWN
from wi_super_root.agent.waiting import drafts, undo_send
from wi_super_root.agent.waiting import store as pa
from wi_super_root.config import get_settings
from wi_super_root.tests._pg import add_user, bound_database, needs_db

pytestmark = needs_db


@pytest_asyncio.fixture
async def db():
    async with bound_database(PendingAgentAction) as manager:
        yield manager


@pytest.fixture
def world(monkeypatch):
    """A 1-second window, a fake Gmail send, no real WhatsApp, no timer (tests call send_due / sweep)."""
    sent, told, timers = [], [], []
    monkeypatch.setattr(get_settings().agent, "undo_send_seconds", 1)

    async def send_email(action, session, user_id):
        sent.append(action.id)
        await asyncio.sleep(0.1)
        action.status = PendingActionStatus.EXECUTED
        await session.commit()
        return f"Sent the email to {action.payload['to']}.", None

    async def tell(user_id, from_number, text):
        told.append(text)

    monkeypatch.setattr(drafts, "_executors", lambda: {"send_email": send_email})
    monkeypatch.setattr(undo_send, "_tell", tell)
    monkeypatch.setattr(undo_send, "_schedule", lambda action_id, seconds: timers.append(action_id))
    return type("World", (), {"sent": sent, "told": told, "timers": timers})


async def _draft(db, user_id):
    async with db.session() as session:
        item = PendingAgentAction(user_id=user_id, kind="send_email", payload={"to": "a@b.test", "subject": "Hi", "body": "x"},
                                  status=PendingActionStatus.PENDING, expires_at=datetime.now(UTC) + timedelta(minutes=15))
        session.add(item)
    return item


async def _row(db, item):
    async with db.session() as session:
        return await session.get(PendingAgentAction, item.id)


def _config(user_id):
    return {"configurable": {"user_id": user_id, "from_number": "+910000000000"}}


async def test_a_yes_queues_the_email_with_undo_and_sends_nothing_yet(db, world):
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    text, artifact = await drafts.carry_out(_config(user_id), pa.ref(item))
    assert text == "Sending to a@b.test in 1 seconds." and [b["title"] for b in artifact["buttons"]] == ["Undo"]
    assert artifact["buttons"][0]["id"].endswith(":u") and world.timers == [item.id] and world.sent == []
    row = await _row(db, item)
    assert row.status == PendingActionStatus.PENDING and row.payload["send_at"]
    assert pa.answers_for(row) == (("u", "undo - don't send it after all (it's about to go)"),)
    assert "can still be undone" in pa.describe(row)


async def test_undo_before_the_window_ends_means_it_is_never_sent(db, world):
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    await drafts.carry_out(_config(user_id), pa.ref(item))
    assert await undo_send.undo(user_id, pa.ref(item)) == undo_send.UNDONE
    await asyncio.sleep(1.1)
    assert await undo_send.send_due(item.id) is None and await undo_send.sweep() == 0
    assert world.sent == [] and (await _row(db, item)).status == PendingActionStatus.CANCELLED


async def test_after_the_window_it_is_sent_once_and_a_late_undo_is_too_late(db, world):
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    await drafts.carry_out(_config(user_id), pa.ref(item))
    assert await undo_send.send_due(item.id) is None                          # not yet: the window is open
    await asyncio.sleep(1.1)
    first, second = await asyncio.gather(undo_send.send_due(item.id), undo_send.sweep())   # timer and sweep race
    assert world.sent == [item.id] and world.told == ["Sent the email to a@b.test."]
    assert (first, second) in (("Sent the email to a@b.test.", 0), (None, 1))
    assert await undo_send.undo(user_id, pa.ref(item)) == undo_send.TOO_LATE


async def test_a_second_yes_while_it_is_queued_doesnt_queue_it_again(db, world):
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    await drafts.carry_out(_config(user_id), pa.ref(item))
    text, _ = await drafts.carry_out(_config(user_id), pa.ref(item))
    assert text == undo_send.ON_ITS_WAY and world.timers == [item.id]


async def test_the_sweep_sends_only_what_is_due(db, world):
    user_id = await add_user(db)
    due, later = await _draft(db, user_id), await _draft(db, user_id)
    await drafts.carry_out(_config(user_id), pa.ref(due))
    await drafts.carry_out(_config(user_id), pa.ref(later))
    async with db.session() as session:                                      # the second one's window is still open
        row = await session.get(PendingAgentAction, later.id)
        row.payload = {**row.payload, "send_at": (datetime.now(UTC) + timedelta(minutes=5)).isoformat()}
    assert await undo_send.sweep(datetime.now(UTC) + timedelta(seconds=2)) == 1
    assert world.sent == [due.id]


async def test_undo_with_nothing_on_its_way(db, world):
    user_id = await add_user(db)
    item = await _draft(db, user_id)                                         # never confirmed
    assert await undo_send.undo(user_id, pa.ref(item)) == undo_send.NOTHING_TO_UNDO
    assert await undo_send.undo(user_id, "ffffffff") == undo_send.NOTHING_TO_UNDO


async def test_with_the_window_off_a_yes_sends_at_once(db, world, monkeypatch):
    monkeypatch.setattr(get_settings().agent, "undo_send_seconds", 0)
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    text, _ = await drafts.carry_out(_config(user_id), pa.ref(item))
    assert text == "Sent the email to a@b.test." and world.sent == [item.id] and world.timers == []


async def test_a_send_that_fails_tells_the_user_once_and_is_never_retried(db, world, monkeypatch):
    """Live 2026-12-16: with no Google the send returned the connect prompt but
    left the email waiting, so the minute sweep sent the prompt again and again."""
    async def not_connected(action, session, user_id):
        return "Connect your Google account so Wi can read your email and calendar.", None

    monkeypatch.setattr(drafts, "_executors", lambda: {"send_email": not_connected})
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    await drafts.carry_out(_config(user_id), pa.ref(item))
    later = datetime.now(UTC) + timedelta(seconds=2)

    assert await undo_send.sweep(later) == 1
    assert await undo_send.sweep(later + timedelta(minutes=1)) == 0          # not again
    assert len(world.told) == 1 and "Connect your Google account" in world.told[0]
    assert "draft is saved" in world.told[0]
    row = await _row(db, item)
    assert row.status == PendingActionStatus.PENDING and not undo_send.queued(row)
    await drafts.carry_out(_config(user_id), pa.ref(item))
    assert undo_send.queued(await _row(db, item))


async def test_lost_response_closes_the_approval_before_sending(db, world, monkeypatch):
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    await drafts.carry_out(_config(user_id), pa.ref(item))
    gmail = MagicMock()
    send = gmail.users.return_value.messages.return_value.send.return_value.execute
    send.side_effect = TimeoutError("private provider details")
    grant = SimpleNamespace(granted_scopes=[GMAIL_SEND_SCOPE])
    monkeypatch.setattr(email_tool, "authed_service", AsyncMock(return_value=(gmail, grant)))
    monkeypatch.setattr(drafts, "_executors", lambda: {"send_email": email_tool.send_email})
    later = datetime.now(UTC) + timedelta(seconds=2)
    await asyncio.gather(undo_send.sweep(later), undo_send.send_due(item.id, later))
    assert await undo_send.sweep(later + timedelta(minutes=1)) == 0
    assert (await _row(db, item)).executed_result == {"outcome": "unconfirmed"}
    assert world.told == [EMAIL_UNKNOWN]
    assert await undo_send.undo(user_id, pa.ref(item)) == EMAIL_UNKNOWN
    send.assert_called_once()
