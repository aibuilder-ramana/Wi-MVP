"""A restart in the middle of a turn: the repair that keeps the thread valid
(agent/memory/chat/checkpoints.py), continuing the cut-off run (graph.
resume_interrupted_run), and the sweep that answers or apologises for it
(whatsapp/recovery.py).

Found 2026-11-29: a restart while a tool ran left the saved thread ending
in a tool call with no result, and the real model then refused every later
turn of that account ("Found AIMessages with tool_calls that do not have a
corresponding ToolMessage")."""
import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.prebuilt import create_react_agent
from sqlalchemy import select

from wi_common.db.models import InboundMessage
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.memory.chat import checkpoints as thread
from wi_super_root.tests._pg import bound_database, needs_db
from wi_super_root.tests.test_nudges_e2e import ScriptedModel
from wi_super_root.tests.test_pipeline import world  # noqa: F401 - a fixture
from wi_super_root.whatsapp import recovery
from wi_super_root.whatsapp.reply import AgentReply

USER = uuid.uuid4()
CONFIG = {"configurable": {"thread_id": str(USER), "user_id": USER}}


class Spy(ScriptedModel):
    """Records what the model was given on each call."""
    seen: list = []

    async def _agenerate(self, messages, *args, **kwargs):
        type(self).seen.append(list(messages))
        return await super()._agenerate(messages, *args, **kwargs)


def _agent(script, tools):
    Spy.seen = []
    return create_react_agent(Spy(messages=iter(script)), tools, checkpointer=InMemorySaver())


def _call(name, call_id="c1"):
    return AIMessage("", tool_calls=[{"name": name, "args": {}, "id": call_id}])


async def _cut_off(agent, started: asyncio.Event) -> None:
    """Runs a turn and stops it while its tool is running, like a restart."""
    turn = asyncio.create_task(agent.ainvoke({"messages": [HumanMessage("what's on my calendar?")]}, CONFIG))
    await asyncio.wait_for(started.wait(), 2)
    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn


def _slow_tool(name="get_upcoming_events"):
    started, runs = asyncio.Event(), []

    @tool(name)
    async def slow() -> str:
        """Lists events."""
        runs.append(1)
        if len(runs) == 1:
            started.set()
            await asyncio.sleep(60)
        return "- Standup at 09:00"

    return slow, started, runs


# --- what counts as unanswered ----------------------------------------------------

def test_only_the_last_tool_calls_without_results_are_unanswered():
    done = [HumanMessage("q"), _call("a", "c1"), ToolMessage("r", tool_call_id="c1"), AIMessage("ok")]
    assert thread.unanswered_tool_calls(done) == []
    two = AIMessage("", tool_calls=[{"name": "a", "args": {}, "id": "c1"}, {"name": "b", "args": {}, "id": "c2"}])
    half = [HumanMessage("q"), two, ToolMessage("r", tool_call_id="c1")]
    assert [c["id"] for c in thread.unanswered_tool_calls(half)] == ["c2"]
    assert thread.unanswered_tool_calls([]) == []


# --- the repair -------------------------------------------------------------------

async def test_a_turn_cut_off_mid_tool_is_repaired_and_the_next_turn_works(monkeypatch):
    slow, started, _ = _slow_tool()
    agent = _agent([_call("get_upcoming_events"), AIMessage("Hello again")], [slow])
    await _cut_off(agent, started)
    assert (await agent.aget_state(CONFIG)).next == ("tools",)

    monkeypatch.setattr(thread, "PROCESS_STARTED", datetime.now(UTC) + timedelta(seconds=1))   # a new process
    assert await thread.repair_interrupted_turn(agent, str(USER), turn_timeout_seconds=180) == 1
    out = await agent.ainvoke({"messages": [HumanMessage("hello?")]}, CONFIG)

    kinds = [type(m).__name__ for m in Spy.seen[-1]]
    assert kinds == ["HumanMessage", "AIMessage", "ToolMessage", "HumanMessage"]     # a valid thread
    assert Spy.seen[-1][2].content == thread.INTERRUPTED_RESULT and Spy.seen[-1][2].status == "error"
    assert out["messages"][-1].content == "Hello again"
    assert await thread.repair_interrupted_turn(agent, str(USER), turn_timeout_seconds=180) == 0   # once


async def test_a_run_that_may_still_be_in_progress_is_left_alone(monkeypatch):
    """Saved by this process within the turn time limit: not repaired."""
    slow, started, _ = _slow_tool()
    agent = _agent([_call("get_upcoming_events")], [slow])
    monkeypatch.setattr(thread, "PROCESS_STARTED", datetime.now(UTC) - timedelta(hours=1))
    await _cut_off(agent, started)
    assert await thread.repair_interrupted_turn(agent, str(USER), turn_timeout_seconds=180) == 0
    later = datetime.now(UTC) + timedelta(seconds=181)
    assert await thread.repair_interrupted_turn(agent, str(USER), turn_timeout_seconds=180, now=later) == 1


async def test_a_finished_thread_needs_no_repair():
    agent = _agent([AIMessage("hi")], [])
    await agent.ainvoke({"messages": [HumanMessage("hello")]}, CONFIG)
    assert await thread.repair_interrupted_turn(agent, str(USER), turn_timeout_seconds=0) == 0


# --- continuing the cut-off run ----------------------------------------------------

@pytest.fixture
def resumable(monkeypatch):
    def use(agent):
        monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_reminders=False: agent)
    return use


async def test_a_run_cut_off_mid_tool_continues_and_answers(resumable):
    slow, started, runs = _slow_tool()
    agent = _agent([_call("get_upcoming_events"), AIMessage("You have standup at 9.")], [slow])
    await _cut_off(agent, started)
    resumable(agent)
    reply = await graph_module.resume_interrupted_run(USER, "+14155550123", "wamid.1")
    assert [m.text for m in reply.messages] == ["You have standup at 9."]
    assert len(runs) == 2                                       # the read ran again, to the end


async def test_a_confirm_is_never_run_twice_on_resume(resumable):
    """It may already have sent the email: the model is told to check instead."""
    slow, started, runs = _slow_tool("confirm_pending")
    agent = _agent([_call("confirm_pending"), AIMessage("I may have sent it - let me check.")], [slow])
    await _cut_off(agent, started)
    resumable(agent)
    reply = await graph_module.resume_interrupted_run(USER, "+14155550123", "wamid.1")
    assert reply.messages[0].text == "I may have sent it - let me check."
    assert len(runs) == 1                                        # not run again
    assert Spy.seen[-1][-1].content == thread.INTERRUPTED_RESULT


async def test_nothing_to_continue_when_the_run_had_finished(resumable):
    agent = _agent([AIMessage("hi")], [])
    await agent.ainvoke({"messages": [HumanMessage("hello")]}, CONFIG)
    resumable(agent)
    assert await graph_module.resume_interrupted_run(USER, "+14155550123", "wamid.1") is None


# --- the sweep ------------------------------------------------------------------------

@pytest.fixture
def people(monkeypatch):
    state = SimpleNamespace(sent=[], replies=[], finished=[], resumed=[], reply=None, user=USER)

    async def resume(user_id, from_number, wamid):
        state.resumed.append((user_id, wamid))
        return state.reply

    async def user_id(from_number):
        return state.user

    async def send_reply(send_fn, buttons_fn, from_number, reply):
        state.replies.append((from_number, [m.text for m in reply.messages]))

    async def finish(wamid, now=None):
        state.finished.append(wamid)

    monkeypatch.setattr(recovery, "resume_interrupted_run", resume)
    monkeypatch.setattr(recovery, "_user_id", user_id)
    monkeypatch.setattr(recovery, "send_agent_reply", send_reply)
    monkeypatch.setattr(recovery, "send_text_message", lambda to, text: state.sent.append((to, text)))
    monkeypatch.setattr(recovery.inbound, "finish_inbound", finish)
    return state


async def test_a_resumed_run_sends_its_answer(people):
    people.reply = AgentReply.from_text("You have standup at 9.")
    assert await recovery.recover_number("+1415", ["w1"]) == "resumed"
    assert people.replies == [("+1415", ["You have standup at 9."])] and people.sent == []
    assert people.resumed == [(USER, "w1")] and people.finished == ["w1"]


async def test_without_a_run_to_continue_the_person_gets_one_apology(people):
    assert await recovery.recover_number("+1415", ["w1"]) == "apologised"
    assert people.sent == [("+1415", recovery.APOLOGY)] and people.finished == ["w1"]


async def test_several_lost_messages_get_one_apology_and_the_latest_is_continued(people):
    people.reply = AgentReply.from_text("Here you go.")
    await recovery.recover_number("+1415", ["w1", "w2"])
    assert people.resumed == [(USER, "w2")] and people.sent == [("+1415", recovery.APOLOGY_SEVERAL)]
    assert people.finished == ["w1", "w2"]


async def test_a_number_without_an_account_gets_the_apology(people):
    people.user = None
    await recovery.recover_number("+1415", ["w1"])
    assert people.resumed == [] and people.sent == [("+1415", recovery.APOLOGY)]


# --- which messages the sweep takes over (real Postgres) ---------------------------------

@pytest_asyncio.fixture
async def inbox():
    async with bound_database(InboundMessage) as manager:
        yield manager


async def _received(db, wamid, ago, status="RECEIVED"):
    async with db.session() as session:
        session.add(InboundMessage(wamid=wamid, from_number="+14155550123", status=status,
                                   received_at=datetime.now(UTC) - ago))
        await session.commit()


@needs_db
async def test_only_messages_cut_off_by_a_restart_are_taken_over(inbox):
    await _received(inbox, "cut-off", timedelta(minutes=5))
    await _received(inbox, "still-running", timedelta(seconds=30))     # may be finishing elsewhere
    await _received(inbox, "long-ago", timedelta(hours=2))             # the person has moved on
    await _received(inbox, "answered", timedelta(minutes=5), status="DONE")
    claimed = await recovery.claim_cut_off(datetime.now(UTC))
    assert [w for w, _, _ in claimed] == ["cut-off"]
    assert await recovery.claim_cut_off(datetime.now(UTC)) == []        # taken once only
    async with inbox.session() as session:
        ours = InboundMessage.wamid.in_(["cut-off", "still-running", "long-ago", "answered"])
        statuses = dict((await session.execute(select(InboundMessage.wamid, InboundMessage.status).where(ours))).all())
    assert statuses == {"cut-off": recovery.RECOVERING, "still-running": "RECEIVED",
                        "long-ago": "RECEIVED", "answered": "DONE"}


@needs_db
async def test_the_sweep_recovers_and_finishes_each_person_once(inbox, people):
    await _received(inbox, "w1", timedelta(minutes=10))
    await _received(inbox, "w2", timedelta(minutes=6))
    assert await recovery.sweep() == {"apologised": 1}
    assert people.sent == [("+14155550123", recovery.APOLOGY_SEVERAL)] and people.finished == ["w1", "w2"]


# --- an answer already sent is never apologised for -----------------------------------

@needs_db
async def test_replied_is_never_recovered_or_reclaimed(inbox):
    from wi_super_root.whatsapp import inbound

    await _received(inbox, "replied", timedelta(minutes=5))
    await inbound.mark_replied("replied")
    assert await recovery.claim_cut_off(datetime.now(UTC)) == []                    # no apology
    assert await inbound.claim_inbound("replied", "+14155550123") is False          # a redelivery is a duplicate
    await inbound.finish_inbound("replied")
    async with inbox.session() as session:
        assert (await session.get(InboundMessage, "replied")).status == "DONE"


@needs_db
async def test_replied_only_moves_a_message_on_from_received(inbox):
    from wi_super_root.whatsapp import inbound

    await _received(inbox, "done-already", timedelta(minutes=1), status="DONE")
    await inbound.mark_replied("done-already")
    async with inbox.session() as session:
        assert (await session.get(InboundMessage, "done-already")).status == "DONE"


async def test_the_turn_marks_the_message_replied_right_after_the_answer_goes_out(world, monkeypatch):
    from wi_super_root.demo.result import RecommendationResult
    from wi_super_root.tests.test_pipeline import _people, answer
    from wi_super_root.whatsapp import turns

    world.flags.nudges_plumbing_enabled = True
    world.flags.demo = True
    world.recs = [RecommendationResult(addendum="x", kind="circle_people", finalists=_people(2))]
    order = []

    async def replied(wamid):
        order.append(("replied", wamid, list(world.sent)))

    async def circle(to, data, query):
        order.append(("cards",))

    monkeypatch.setattr(turns.inbound, "mark_replied", replied)
    await answer(world, body="who can fix my roof?", message_id="wamid.R1", send_carousel_fn=circle)
    assert order == [("replied", "wamid.R1", ["the answer"]), ("cards",)]


async def test_without_the_inbound_record_nothing_is_marked(world, monkeypatch):
    from wi_super_root.tests.test_pipeline import answer
    from wi_super_root.whatsapp import turns

    marked = []

    async def replied(wamid):
        marked.append(wamid)

    monkeypatch.setattr(turns.inbound, "mark_replied", replied)
    await answer(world, message_id="wamid.R2")              # plumbing off in the test world
    assert marked == [] and world.sent == ["the answer"]
