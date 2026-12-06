"""Nothing happens twice, against a real Postgres: a yes or no claims its
draft under a row lock (waiting/store.claim) so two at once - a double
tap, a redelivered message, a second process during a deploy - can't both
act; and a person's turns don't overlap across processes
(whatsapp/turn_lock.py)."""
import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import pytest_asyncio

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_super_root.agent.waiting import drafts
from wi_super_root.agent.waiting import store as pa
from wi_super_root.tests._pg import add_user, bound_database, needs_db
from wi_super_root.whatsapp import turn_lock

pytestmark = needs_db

# The real lock - conftest swaps turn_lock.across_processes for a no-op elsewhere.
ACROSS_PROCESSES = turn_lock.across_processes


@pytest_asyncio.fixture
async def db():
    async with bound_database(PendingAgentAction) as manager:
        yield manager


async def _draft(db, user_id, minutes=15):
    async with db.session() as session:
        item = PendingAgentAction(user_id=user_id, kind="send_email", payload={"to": "a@b.test", "subject": "hi", "body": "x"},
                                  status=PendingActionStatus.PENDING, expires_at=datetime.now(UTC) + timedelta(minutes=minutes))
        session.add(item)
    return item


async def _status(db, item):
    async with db.session() as session:
        return (await session.get(PendingAgentAction, item.id)).status


def _slow_sender(sent):
    async def send_email(action, session, user_id):
        sent.append(action.id)
        await asyncio.sleep(0.3)                       # the Gmail call, while a second yes arrives
        action.status = PendingActionStatus.EXECUTED
        await session.commit()
        return "Sent the email to a@b.test.", None
    return send_email


async def test_two_yeses_at_once_send_the_email_once(db, monkeypatch):
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    sent = []
    monkeypatch.setattr(drafts, "_executors", lambda: {"send_email": _slow_sender(sent)})
    config = {"configurable": {"user_id": user_id}}
    first, second = await asyncio.gather(drafts.carry_out(config, pa.ref(item)), drafts.carry_out(config, pa.ref(item)))
    assert sent == [item.id]                                                  # once
    assert sorted([first[0], second[0]]) == sorted(["Sent the email to a@b.test.", drafts.ALREADY_SETTLED])
    assert await _status(db, item) == PendingActionStatus.EXECUTED


async def test_a_yes_and_a_no_at_once_do_one_of_them(db, monkeypatch):
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    sent = []
    monkeypatch.setattr(drafts, "_executors", lambda: {"send_email": _slow_sender(sent)})
    config = {"configurable": {"user_id": user_id}}
    replies = await asyncio.gather(drafts.carry_out(config, pa.ref(item)), drafts.cancel(config, pa.ref(item)))
    status = await _status(db, item)
    # The loser does nothing: it either waited on the row lock and found the draft settled,
    # or came after the winner committed and found nothing waiting - both say so.
    assert any(text == drafts.ALREADY_SETTLED or text.startswith("There's nothing waiting") for text, _ in replies)
    assert (status, len(sent)) in ((PendingActionStatus.EXECUTED, 1), (PendingActionStatus.CANCELLED, 0))


async def test_a_yes_after_a_no_does_nothing(db, monkeypatch):
    user_id = await add_user(db)
    item = await _draft(db, user_id)
    sent = []
    monkeypatch.setattr(drafts, "_executors", lambda: {"send_email": _slow_sender(sent)})
    config = {"configurable": {"user_id": user_id}}
    await drafts.cancel(config, pa.ref(item))
    text, _ = await drafts.carry_out(config, pa.ref(item))
    assert sent == [] and await _status(db, item) == PendingActionStatus.CANCELLED
    assert "nothing" in text.lower()                                       # told, nothing done


async def test_an_expired_or_settled_draft_cannot_be_claimed(db):
    user_id = await add_user(db)
    expired = await _draft(db, user_id, minutes=-1)
    done = await _draft(db, user_id)
    async with db.session() as session:
        (await session.get(PendingAgentAction, done.id)).status = PendingActionStatus.EXECUTED
    async with db.session() as session:
        assert await pa.claim(session, expired) is None and await pa.claim(session, done) is None
    live = await _draft(db, user_id)
    async with db.session() as session:
        assert (await pa.claim(session, live)).id == live.id


# --- one turn at a time per person, across processes ---------------------------------------

async def test_a_second_turn_for_the_same_person_waits_then_runs_without_the_lock(db):
    async with ACROSS_PROCESSES("+910000000001", wait_seconds=1) as first:
        async with ACROSS_PROCESSES("+910000000001", wait_seconds=0.5) as second:
            assert first is True and second is False                          # waited, then ran anyway
        async with ACROSS_PROCESSES("+910000000002", wait_seconds=0.5) as other:
            assert other is True                                              # another person isn't held up
    async with ACROSS_PROCESSES("+910000000001", wait_seconds=0.5) as again:
        assert again is True                                                  # released when the turn ended


async def test_the_lock_is_handed_over_when_the_first_turn_ends(db):
    order = []

    async def turn(name, hold):
        async with ACROSS_PROCESSES("+910000000003", wait_seconds=3) as held:
            order.append((name, held))
            await asyncio.sleep(hold)

    await asyncio.gather(turn("first", 0.5), asyncio.sleep(0.1))
    await asyncio.gather(turn("a", 0.4), turn("b", 0))
    assert [held for _, held in order] == [True, True, True]


async def test_with_no_database_the_turn_still_runs(monkeypatch):
    class Broken:
        async def connect(self):
            raise OSError("db down")

    monkeypatch.setattr(turn_lock.db_manager, "_engine", Broken())
    async with ACROSS_PROCESSES(f"+91{uuid.uuid4().int % 10**10:010d}", wait_seconds=0.1) as held:
        assert held is False


def test_the_key_is_stable_and_per_number():
    assert turn_lock.lock_key("+911234567890") == turn_lock.lock_key("+911234567890")
    assert turn_lock.lock_key("+911234567890") != turn_lock.lock_key("+911234567891")


# --- a changed draft replaces the old one ---------------------------------------------------

async def test_the_changed_draft_closes_the_old_one_so_its_yes_cannot_send(db):
    user_id = await add_user(db)
    old = await _draft(db, user_id)
    await asyncio.sleep(0.01)
    new = await _draft(db, user_id)                                             # "make it 4pm": the new version
    assert await pa.supersede(user_id, pa.ref(old)) is True
    assert await _status(db, old) == PendingActionStatus.CANCELLED and await _status(db, new) == PendingActionStatus.PENDING
    async with db.session() as session:
        assert await pa.claim(session, old) is None                             # an old [Yes] finds nothing


async def test_with_no_new_draft_the_old_one_stays(db):
    user_id = await add_user(db)
    old = await _draft(db, user_id)
    async with db.session() as session:
        session.add(PendingAgentAction(user_id=user_id, kind="create_event", payload={}, status=PendingActionStatus.PENDING,
                                       expires_at=datetime.now(UTC) + timedelta(minutes=15)))   # newer, but another kind
    assert await pa.supersede(user_id, pa.ref(old)) is False                    # the agent asked a question instead
    assert await _status(db, old) == PendingActionStatus.PENDING
