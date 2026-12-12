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
        web = await add_user(db, phone_number=None, email="asha@example.com", name="Asha", google_sub="sub-asha")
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
        assert kept.google_sub == "sub-asha"                                  # the primary Google account came along
        assert gone is None and faked["deleted"] == [web]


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
