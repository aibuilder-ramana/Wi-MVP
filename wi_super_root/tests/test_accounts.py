"""Folding one account into another and clearing idle guests
(wi_super_root/accounts.py), against a disposable Postgres. The agent thread
and the delete-everywhere step are faked; the row moves are real SQL.

- The words of `from`'s chat are added to `into`'s, with their times.
- Rows pointing at `from` move to `into`; one that would collide with
  `into`'s own (same preference key) stays and goes with `from`.
- `from`'s email (its Google sign-in) moves to `into` when `into` has none.
- Guests idle for GUEST_IDLE_DAYS are deleted; members and fresh guests stay.
"""
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from sqlalchemy import select, text

from wi_common.db.models import User, UserPreference
from wi_super_root import accounts, internal_api
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.tests._pg import add_user, bound_database, needs_db

THEN = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


@pytest.fixture
def faked(monkeypatch):
    state: dict = {"threads": {}, "appended": {}, "deleted": []}

    async def load_thread(graph, thread_id):
        return state["threads"].get(thread_id, [])

    async def append(user_id, from_number, messages):
        state["appended"].setdefault(user_id, []).extend(messages)

    async def delete_everywhere(user, phone):
        from wi_common.db.session import db_manager

        state["deleted"].append(user.id)
        async with db_manager.session() as session:
            await session.execute(text("DELETE FROM users WHERE id = :id"), {"id": user.id})
            await session.commit()
        return {"status": "ok"}

    monkeypatch.setattr(accounts.memory_context, "load_thread", load_thread)
    monkeypatch.setattr(accounts, "append_to_thread", append)
    monkeypatch.setattr(internal_api, "delete_account_everywhere", delete_everywhere)
    monkeypatch.setattr("wi_super_root.agent.graph.get_agent_graph", lambda *a, **k: object())
    return state


def _pref(user_id, key, value):
    return UserPreference(user_id=user_id, key=key, text=value)


@needs_db
async def test_a_merge_moves_the_chat_the_rows_and_the_email(faked):
    async with bound_database(UserPreference) as db:
        web = await add_user(db, phone_number=None, email="asha@example.com", name="Asha")
        phone = await add_user(db, phone_number="+918000000011")
        async with db.session() as session:
            session.add_all([_pref(web, "diet", "vegetarian"), _pref(web, "language", "Hindi"),
                             _pref(phone, "language", "English")])
            await session.commit()
        faked["threads"][str(web)] = [HumanMessage("plan my week", id=thread_messages.stamped_id(THEN)),
                                      AIMessage("Here's a plan", id=thread_messages.stamped_id(THEN))]

        result = await accounts.merge(web, phone)

        words = faked["appended"][phone]
        assert [(type(m).__name__, m.content) for m in words] == [("HumanMessage", "plan my week"), ("AIMessage", "Here's a plan")]
        assert thread_messages.stamped_time(words[0]).replace(microsecond=0) == THEN
        assert result["moved"] == {"user_preferences": 1}
        async with db.session() as session:
            prefs = {(p.key, p.text) for p in (await session.execute(
                select(UserPreference).where(UserPreference.user_id == phone))).scalars()}
            kept = await session.get(User, phone)
            gone = await session.get(User, web)
        assert prefs == {("diet", "vegetarian"), ("language", "English")}     # its own language wins
        assert kept.email == "asha@example.com" and kept.name == "Asha" and kept.phone_number == "+918000000011"
        assert gone is None and faked["deleted"] == [web]


async def _guest(db):
    guest = await add_user(db, phone_number=None)
    async with db.session() as session:
        (await session.get(User, guest)).preferences = {"guest": True, "guest_messages": 2}
        await session.commit()
    return guest


class _Graph:
    def __init__(self, state):
        self.state = state

    async def aupdate_state(self, config, values):
        self.state["web_appended"].setdefault(config["configurable"]["thread_id"], []).extend(values["messages"])


class _Saver:
    def __init__(self, state):
        self.state = state

    async def adelete_thread(self, thread_id):
        self.state["threads_deleted"].append(thread_id)


@needs_db
async def test_a_guests_free_chat_continues_the_accounts_latest_web_chat(faked, monkeypatch):
    """Owner, 2026-12-16 (live): signing in after free messages showed them as a
    separate chat, which looked like the earlier conversation was replaced."""
    from wi_common.db.models import Problem, ProblemMessage
    from wi_super_root.agent.memory.chat import threads

    faked.update(web_appended={}, threads_deleted=[])
    monkeypatch.setattr("wi_super_root.agent.graph.get_agent_graph", lambda *a, **k: _Graph(faked))
    monkeypatch.setattr(accounts, "get_checkpointer", lambda: _Saver(faked))
    async with bound_database(Problem, ProblemMessage) as db:
        member = await add_user(db, phone_number="+918000000031")
        guest = await _guest(db)
        async with db.session() as session:
            older = Problem(user_id=member, channel="web", title="Knee pain", last_message_at=THEN)
            latest = Problem(user_id=member, channel="web", title="Visa", last_message_at=THEN + timedelta(hours=1))
            free = Problem(user_id=guest, channel="web", title="Visa again")
            session.add_all([older, latest, free])
            await session.commit()
            older_id, latest_id, free_id = older.id, latest.id, free.id
        faked["threads"][threads.web_thread(free_id)] = [
            HumanMessage("and the fee?", id=thread_messages.stamped_id(THEN)),
            AIMessage("It is 160 USD", id=thread_messages.stamped_id(THEN))]

        result = await accounts.merge(guest, member)

        added = faked["web_appended"][threads.web_thread(latest_id)]
        assert [m.content for m in added] == ["and the fee?", "It is 160 USD"] and result["web_messages"] == 2
        assert faked["threads_deleted"] == [threads.web_thread(free_id)]
        async with db.session() as session:
            chats = {p.id: p for p in (await session.execute(select(Problem))).scalars()}
        assert set(chats) == {older_id, latest_id}                       # no separate chat for the free messages
        assert chats[latest_id].last_message_at > THEN + timedelta(hours=1)  # it opens first


@needs_db
async def test_a_guest_merged_into_an_account_without_web_chats_keeps_its_chat(faked):
    from wi_common.db.models import Problem, ProblemMessage

    async with bound_database(Problem, ProblemMessage) as db:
        member = await add_user(db, phone_number="+918000000032")
        guest = await _guest(db)
        async with db.session() as session:
            free = Problem(user_id=guest, channel="web", title="Visa")
            session.add(free)
            await session.commit()
            free_id = free.id

        result = await accounts.merge(guest, member)

        assert result["web_messages"] == 0
        async with db.session() as session:
            assert (await session.get(Problem, free_id)).user_id == member


@needs_db
async def test_the_same_account_or_a_missing_one_is_refused(faked):
    async with bound_database() as db:
        one = await add_user(db)
        with pytest.raises(accounts.MergeRefused):
            await accounts.merge(one, one)
        with pytest.raises(accounts.MergeRefused):
            await accounts.merge(uuid.uuid4(), one)


@needs_db
async def test_idle_guests_are_deleted_and_nobody_else(faked):
    async with bound_database() as db:
        idle = await add_user(db, phone_number=None)
        fresh = await add_user(db, phone_number=None)
        member = await add_user(db)
        async with db.session() as session:
            await session.execute(text(
                "UPDATE users SET preferences = '{\"guest\": true}'::jsonb, updated_at = :at WHERE id = ANY(:ids)"),
                {"at": datetime.now(UTC) - timedelta(days=accounts.GUEST_IDLE_DAYS + 1), "ids": [idle, member]})
            await session.execute(text("UPDATE users SET preferences = '{}'::jsonb WHERE id = :id"), {"id": member})
            await session.execute(text("UPDATE users SET preferences = '{\"guest\": true}'::jsonb WHERE id = :id"),
                                  {"id": fresh})
            await session.commit()
        assert await accounts.sweep_guests() == 1
        assert faked["deleted"] == [idle]
