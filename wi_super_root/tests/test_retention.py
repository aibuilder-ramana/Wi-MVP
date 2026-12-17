"""Chat retention (agent/memory/chat/retention.py): turns older than 30 days become a
summary, the checkpoints holding them are deleted, and expired drafts, old
message previews and ended short-term memories go too. Runs against a real Postgres checkpointer: deleting
the old checkpoints is the point."""
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.prebuilt import create_react_agent
from sqlalchemy import text

from wi_common.tests.test_web_live_db import live_db  # noqa: F401 - fixture
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import retention as retention

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL", "")
requires_db = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")
NOW = datetime.now(UTC)
OLD = NOW - timedelta(days=40)


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class FakeClient:
    def __init__(self, answer="- Prefers morning flights", fail=False):
        self.answer, self.fail, self.prompts = answer, fail, []

    def complete(self, system, user, max_tokens, _stop, temperature):
        self.prompts.append(user)
        if self.fail:
            raise RuntimeError("model down")
        return self.answer


# --- pure rules ------------------------------------------------------------------

def test_a_stamped_id_records_when_the_message_was_added():
    assert thread_messages.stamped_time(HumanMessage("hi", id=thread_messages.stamped_id(OLD))).replace(microsecond=0) \
        == OLD.replace(microsecond=0)
    assert thread_messages.stamped_time(HumanMessage("hi", id="lc-123")) is None


def test_the_cut_never_keeps_a_tool_result_without_its_call():
    call = AIMessage("", id="a1", tool_calls=[{"id": "t1", "name": "search_email", "args": {}}])
    result = ToolMessage("email text", tool_call_id="t1", id="t1r")
    answer = AIMessage("You have 2 emails", id="a2")
    times = {"a1": OLD, "t1r": NOW, "a2": NOW}
    assert thread_messages.first_kept_index([call, result, answer], times, NOW - timedelta(days=30)) == 2


def test_the_summary_is_written_from_messages_never_from_tool_results():
    messages = [HumanMessage("find my bank email"), ToolMessage("Your OTP is 448812", tool_call_id="t"),
                AIMessage("Found it: your bank wrote yesterday")]
    written = thread_messages.transcript(messages)
    assert "448812" not in written and "User: find my bank email" in written and "Wi: Found it" in written


# --- a real thread on Postgres -----------------------------------------------------

@pytest.fixture
async def saver(live_db, monkeypatch):  # noqa: F811 - live_db points db_manager at the test database
    async with AsyncPostgresSaver.from_conn_string(TEST_URL.replace("postgresql+asyncpg://", "postgresql://")) as cp:
        await cp.setup()
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            await cp.conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed names
        monkeypatch.setattr(retention, "get_checkpointer", lambda: cp)
        yield cp


def agent_with(saver, *replies):
    agent = create_react_agent(ScriptedModel(messages=iter([AIMessage(r) for r in replies])), [], checkpointer=saver)
    graph_module._graphs.clear()
    graph_module._graphs[(False, False)] = agent
    return agent


async def say(agent, user_id, content, at=None):
    message = HumanMessage(content, id=thread_messages.stamped_id(at)) if at else ("user", content)
    await agent.ainvoke({"messages": [message]}, config={"configurable": {"thread_id": str(user_id)}})


async def sql(statement, **params):
    from wi_common.db.session import db_manager

    async with db_manager.session() as session:
        return await session.execute(text(statement), params)


async def state(agent, user_id):
    return (await agent.aget_state({"configurable": {"thread_id": str(user_id)}})).values["messages"]


async def stored_bytes(saver, user_id) -> bytes:
    rows = []
    for sql in ("SELECT checkpoint::text, metadata::text FROM checkpoints WHERE thread_id = %s",
                "SELECT blob FROM checkpoint_blobs WHERE thread_id = %s",
                "SELECT blob FROM checkpoint_writes WHERE thread_id = %s"):
        cur = await saver.conn.execute(sql, (str(user_id),))
        # The checkpointer's connection returns rows as dicts.
        rows += [b"|".join(v if isinstance(v, bytes) else str(v).encode() for v in r.values() if v is not None)
                 for r in await cur.fetchall()]
    return b"\n".join(rows)


@requires_db
async def test_old_turns_become_a_summary_and_their_checkpoints_are_deleted(saver, monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(retention, "fast_client", lambda usage: client)
    user_id = uuid.uuid4()
    agent = agent_with(saver, "Looking at flights to Mumbai", "Your meeting is at 3pm")
    await say(agent, user_id, "find me a flight to Mumbai OLDSECRET", at=OLD)
    await say(agent, user_id, "when is my meeting", at=NOW - timedelta(days=2))
    assert b"OLDSECRET" in await stored_bytes(saver, user_id)             # the check below can fail

    assert await retention.compact_thread(user_id, NOW) == "compacted"

    messages = await state(agent, user_id)
    assert isinstance(messages[0], SystemMessage) and "Prefers morning flights" in messages[0].content
    assert [m.content for m in messages[1:]] == ["when is my meeting", "Your meeting is at 3pm"]
    assert all(thread_messages.stamped_time(m) for m in messages[1:])          # ages survive the prune
    assert "OLDSECRET" in client.prompts[0]                               # the summary saw the old turn...
    assert b"OLDSECRET" not in await stored_bytes(saver, user_id)          # ...and no checkpoint still holds it
    cur = await saver.conn.execute("SELECT count(*) AS n FROM checkpoints WHERE thread_id = %s", (str(user_id),))
    assert (await cur.fetchone())["n"] == 1


@requires_db
async def test_a_conversation_carries_on_normally_after_compaction(saver, monkeypatch):
    monkeypatch.setattr(retention, "fast_client", lambda usage: FakeClient())
    user_id = uuid.uuid4()
    agent = agent_with(saver, "ok", "Sure, tomorrow at 9")
    await say(agent, user_id, "old question", at=OLD)
    await retention.compact_thread(user_id, NOW)
    await say(agent, user_id, "remind me tomorrow")
    assert [type(m).__name__ for m in await state(agent, user_id)] == ["SystemMessage", "HumanMessage", "AIMessage"]


@requires_db
async def test_messages_from_before_stamping_get_their_age_from_the_checkpoints(saver, monkeypatch):
    monkeypatch.setattr(retention, "fast_client", lambda usage: FakeClient(answer="NONE"))
    user_id = uuid.uuid4()
    agent = agent_with(saver, "hello")
    await say(agent, user_id, "hi")                                       # unstamped, like today's threads
    assert await retention.compact_thread(user_id, NOW) == "kept"    # it's recent
    assert await retention.compact_thread(user_id, NOW + timedelta(days=31)) == "deleted"
    assert (await agent.aget_state({"configurable": {"thread_id": str(user_id)}})).values == {}   # nothing left


@tool
def lookup(query: str) -> str:
    """A stand-in tool: production's agent has tools, which adds the routing
    step that crashed on an emptied thread."""
    return "found"


@requires_db
async def test_a_thread_with_nothing_left_is_deleted_not_emptied(saver, monkeypatch):
    """2026-11-28 in production: every message older than the window and no
    summary - writing an empty list made the tool-using agent's routing read
    messages[-1] ("list index out of range"), and the sweep stopped."""
    monkeypatch.setattr(retention, "fast_client", lambda usage: FakeClient(fail=True))
    user_id = uuid.uuid4()
    agent = create_react_agent(ScriptedModel(messages=iter([AIMessage("ok")])), [lookup], checkpointer=saver)
    graph_module._graphs.clear()
    graph_module._graphs[(False, False)] = agent
    await say(agent, user_id, "OLDSECRET", at=OLD)
    assert await retention.compact_thread(user_id, NOW) == "deleted"
    assert b"OLDSECRET" not in await stored_bytes(saver, user_id)
    cur = await saver.conn.execute("SELECT count(*) AS n FROM checkpoints WHERE thread_id = %s", (str(user_id),))
    assert (await cur.fetchone())["n"] == 0


@requires_db
async def test_one_failing_thread_never_stops_the_sweep(saver, monkeypatch, caplog):
    """The error handler itself used to raise (a reserved logging key)."""
    agent = agent_with(saver, "a", "b")
    broken, fine = uuid.uuid4(), uuid.uuid4()
    await say(agent, broken, "x", at=OLD)
    await say(agent, fine, "y", at=OLD)

    async def compact(user_id, now):
        if user_id == broken:
            raise RuntimeError("bad thread")
        return "compacted"

    monkeypatch.setattr(retention, "compact_thread", compact)
    later = datetime.now(UTC) + timedelta(days=40)                        # both threads idle by then
    outcomes = await retention._sweep_threads(later)
    assert outcomes == {"failed": 1, "compacted": 1}
    assert any(getattr(r, "thread_prefix", None) == str(broken)[:8] for r in caplog.records)


@requires_db
async def test_a_failed_summary_still_drops_the_old_turns(saver, monkeypatch):
    monkeypatch.setattr(retention, "fast_client", lambda usage: FakeClient(fail=True))
    user_id = uuid.uuid4()
    agent = agent_with(saver, "ok", "fine")
    await say(agent, user_id, "OLDSECRET", at=OLD)
    await say(agent, user_id, "new", at=NOW)
    assert await retention.compact_thread(user_id, NOW) == "compacted"
    assert [m.content for m in await state(agent, user_id)] == ["new", "fine"]
    assert b"OLDSECRET" not in await stored_bytes(saver, user_id)


@requires_db
async def test_the_sweep_compacts_idle_threads_leaves_active_ones_and_clears_old_rows(saver, monkeypatch):
    monkeypatch.setattr(retention, "fast_client", lambda usage: FakeClient())
    idle, busy = uuid.uuid4(), uuid.uuid4()
    agent = agent_with(saver, "a", "b", "c")
    await say(agent, idle, "OLDSECRET", at=OLD)
    await say(agent, busy, "OLDSECRET too", at=OLD)                         # its last checkpoint is just now

    owner_id = uuid.uuid4()
    from wi_common.db.models import User
    from wi_common.db.session import db_manager

    async with db_manager.session() as session:
        session.add(User(id=owner_id, phone_number="+918000000001", invite_code="INV1CHATRET"))
    await sql("INSERT INTO pending_agent_actions (id, user_id, kind, payload, status, expires_at, created_at, updated_at) "
              "VALUES (:a, :u, 'send_email', '{}', 'PENDING', now() - interval '2 days', now(), now()), "
              "(:b, :u, 'send_email', '{}', 'PENDING', now() + interval '1 day', now(), now()), "
              "(:c, :u, 'send_email', '{}', 'PENDING', now() - interval '40 days', now(), now()), "
              "(:d, :u, 'send_email', '{\"send_at\": \"2026-01-01T00:00:00+00:00\"}', 'PENDING', "
              "now() - interval '2 days', now(), now())",
              a=uuid.uuid4(), b=uuid.uuid4(), c=uuid.uuid4(), d=uuid.uuid4(), u=owner_id)
    await sql("INSERT INTO query_events (id, phone_number, question_preview, status, error_message, created_at, updated_at) "
              "VALUES (:a, '+1', 'OLD PREVIEW', 'SUCCESS', 'boom', now() - interval '40 days', now()), "
              "(:b, '+1', 'new preview', 'SUCCESS', NULL, now(), now())", a=uuid.uuid4(), b=uuid.uuid4())
    await sql("INSERT INTO user_memories (id, user_id, text, importance, source, valid_from, expires_at, recall_count, "
              "created_at, updated_at) VALUES "
              "(:a, :u, 'In Delhi until Fri 4 Dec', 5, 'explicit', now(), now() - interval '1 hour', 0, now(), now()), "
              "(:b, :u, 'Exam on Mon 14 Dec', 5, 'explicit', now(), now() + interval '9 days', 0, now(), now()), "
              "(:c, :u, 'Daughter Anya is 7', 5, 'explicit', now(), NULL, 0, now(), now())",
              a=uuid.uuid4(), b=uuid.uuid4(), c=uuid.uuid4(), u=owner_id)

    await sql("INSERT INTO expert_recommendations (token, user_id, expert_id, question, reason, expert_profile, "
              "expires_at, created_at, updated_at) VALUES "
              "('old-link', :u, 'gen-a', 'q', '', '{\"name\": \"A\", \"context\": {\"about_user\": \"x\"}}', "
              "now() - interval '1 hour', now(), now()), "
              "('live-link', :u, 'gen-b', 'q', '', '{\"name\": \"B\", \"context\": {\"about_user\": \"y\"}}', "
              "now() + interval '1 day', now(), now())", u=owner_id)

    later = datetime.now(UTC) + timedelta(minutes=30)                       # busy is still within the hour
    result = await retention.sweep(later)
    assert result is not None and result["active"] == 2                     # both were touched within the hour
    assert result["memories_expired"] == 1                                  # only the ended one
    assert result["expert_contexts_cleared"] == 1                           # only the expired link's
    result = await retention.sweep(later + timedelta(hours=1))
    assert result["compacted"] == 2 and result["drafts_deleted"] == 0 and result["previews_cleared"] == 0

    previews = [r[0] for r in (await sql("SELECT question_preview FROM query_events ORDER BY created_at")).all()]
    # Timed out: kept, inactive, so a button can still answer it; older than the chat retention: deleted;
    # an email queued for sending is left to undo_send's sweep.
    drafts = sorted(tuple(r) for r in (await sql(
        "SELECT status::text, payload->>'timed_out', payload ? 'send_at' FROM pending_agent_actions")).all())
    assert previews == ["", "new preview"]
    assert drafts == [("EXPIRED", "true", False), ("PENDING", None, False), ("PENDING", None, True)]
    memories = sorted(r[0] for r in (await sql("SELECT text FROM user_memories")).all())
    assert memories == ["Daughter Anya is 7", "Exam on Mon 14 Dec"]
    links = sorted(tuple(r) for r in (await sql(
        "SELECT token, expert_profile->>'name', expert_profile ? 'context' FROM expert_recommendations")).all())
    assert links == [("live-link", "B", True), ("old-link", "A", False)]     # the expert stays, the context goes


@requires_db
async def test_only_one_sweep_runs_at_a_time(saver):
    from wi_common.db.session import db_manager

    async with db_manager.session() as holder:
        await holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": retention._LOCK_KEY})
        try:
            assert await retention.sweep() is None
        finally:
            await holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": retention._LOCK_KEY})
