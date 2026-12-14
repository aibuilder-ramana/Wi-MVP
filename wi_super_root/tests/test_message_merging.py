"""Messages sent close together are answered as one (whatsapp/inbox.py,
docs/agent/AGENT_ISSUES.md W-008). Live, 9 Dec: "…tomorrow 8:30 meet this online
skin care specialist" + "ist time." 7 s later got two near-identical
replies."""
import asyncio

import pytest

from wi_super_root.agent import graph
from wi_super_root.config import get_settings
from wi_super_root.whatsapp import inbox
from wi_super_root.whatsapp import turns as pipeline
from wi_super_root.whatsapp.reply import AgentReply

# --- the inbox on its own ----------------------------------------------------------------------


async def test_messages_sent_close_together_are_taken_as_one():
    box = inbox.Inbox()
    first, second = inbox.Inbound("send the invite at 8:30", "m1"), inbox.Inbound("ist time.", "m2")
    box.add("111", first)
    box.add("111", second)
    taken = await box.take("111", first, settle=0.0, max_wait=0.0)
    assert taken is not None and taken.body == "send the invite at 8:30\nist time."
    assert taken.message_ids == ("m1", "m2")
    assert await box.take("111", second, settle=0.0, max_wait=0.0) is None     # already answered


async def test_a_turn_waits_for_the_person_to_pause():
    box = inbox.Inbox()
    first = inbox.Inbound("send the invite at 8:30", "m1")
    box.add("111", first)

    async def type_more():
        await asyncio.sleep(0.03)
        box.add("111", inbox.Inbound("ist time.", "m2"))

    more = asyncio.create_task(type_more())
    taken = await box.take("111", first, settle=0.08, max_wait=1.0)
    await more
    assert taken is not None and [i.message_id for i in taken.items] == ["m1", "m2"]


async def test_the_wait_never_runs_past_its_limit():
    box = inbox.Inbox()
    first = inbox.Inbound("a", "m1")
    box.add("111", first)
    loop = asyncio.get_running_loop()
    started = loop.time()
    await box.take("111", first, settle=5.0, max_wait=0.05)
    assert loop.time() - started < 1.0


async def test_a_button_tap_is_never_merged():
    box = inbox.Inbox()
    text, tap = inbox.Inbound("ist time.", "m1"), inbox.Inbound("oi:abcd1234:y", "m2", tap=True)
    box.add("111", text)
    box.add("111", tap)
    assert (await box.take("111", tap, settle=0.0, max_wait=0.0)).body == "oi:abcd1234:y"
    assert (await box.take("111", text, settle=0.0, max_wait=0.0)).body == "ist time."


async def test_a_message_that_came_before_the_reply_went_out_follows_it():
    box = inbox.Inbox()
    early = inbox.Inbound("ist time.", "m2")
    box.replied("111", "send the invite at 8:30")              # the reply goes out after "ist time." came in
    box.add("111", early)
    assert (await box.take("111", early, settle=0.0, max_wait=0.0)).follows == "send the invite at 8:30"

    later = inbox.Inbound("thanks", "m3")                       # after that reply: a new message
    box.add("111", later)
    assert (await box.take("111", later, settle=0.0, max_wait=0.0)).follows is None


async def test_other_people_are_separate():
    box = inbox.Inbox()
    mine, theirs = inbox.Inbound("a", "m1"), inbox.Inbound("b", "m2")
    box.add("111", mine)
    box.add("222", theirs)
    assert (await box.take("111", mine, settle=0.0, max_wait=0.0)).body == "a"
    assert (await box.take("222", theirs, settle=0.0, max_wait=0.0)).body == "b"


def test_the_follow_up_note_tells_the_agent_not_to_repeat_itself():
    note = graph.follow_up_note("send the invite at 8:30")
    assert "send the invite at 8:30" in note and "Don't repeat your last reply" in note


# --- through the WhatsApp turn -----------------------------------------------------------------


@pytest.fixture
def world(monkeypatch):
    sent: list[str] = []
    turns: list[tuple[str, str | None]] = []
    delays: dict[str, float] = {}

    async def produce(turn, outcome):
        turns.append((turn.body, turn.follows))
        await asyncio.sleep(delays.get(turn.body, 0))
        outcome.agent_reply = AgentReply.from_text(f"answer to {turn.body}")
        outcome.answer = outcome.agent_reply.text

    async def send_reply(send_fn, _buttons, to, reply, confirm_fn=None):
        sent.append(reply.text)

    async def record(*args, **kwargs):
        return None

    monkeypatch.setattr(pipeline, "_produce_answer", produce)
    monkeypatch.setattr(pipeline, "send_agent_reply", send_reply)
    monkeypatch.setattr(pipeline, "_record_agent_event", record)
    monkeypatch.setattr(pipeline, "_INBOX", inbox.Inbox())
    agent = get_settings().agent
    monkeypatch.setattr(agent, "message_merge_seconds", 0.05)
    monkeypatch.setattr(agent, "message_merge_max_seconds", 1.0)
    return sent, turns, delays


async def test_two_quick_messages_get_one_reply(world):
    sent, turns, _ = world
    first = asyncio.create_task(pipeline._answer_via_agent("111", "send the invite at 8:30", lambda *a: "w"))
    await asyncio.sleep(0.01)
    second = asyncio.create_task(pipeline._answer_via_agent("111", "ist time.", lambda *a: "w"))
    await asyncio.gather(first, second)
    assert sent == ["answer to send the invite at 8:30\nist time."]


async def test_a_message_sent_while_wi_is_answering_is_told_to_the_agent_as_a_follow_up(world):
    """The live case: "ist time." came 7 s later, while the first answer was being written."""
    sent, turns, delays = world
    delays["send the invite at 8:30"] = 0.2
    first = asyncio.create_task(pipeline._answer_via_agent("111", "send the invite at 8:30", lambda *a: "w"))
    await asyncio.sleep(0.12)                                  # past the pause, while the answer is being written
    second = asyncio.create_task(pipeline._answer_via_agent("111", "ist time.", lambda *a: "w"))
    await asyncio.gather(first, second)
    assert turns == [("send the invite at 8:30", None), ("ist time.", "send the invite at 8:30")]
    assert len(sent) == 2


async def test_the_note_goes_in_front_of_the_message_the_agent_reads(monkeypatch):
    seen = []

    async def run_agent(_graph, _config, text, _open_items_on):
        seen.append(text)
        return AgentReply.from_text("ok")

    monkeypatch.setattr(graph, "_run_agent", run_agent)
    plan = graph.reply_handle.Plan()
    config = {"configurable": {"user_id": "u"}}
    await graph._carry_out(object(), config, [plan], "ist time.", "", True, graph.follow_up_note("send at 8:30"))
    assert seen == [graph.follow_up_note("send at 8:30") + " ist time."]
    await graph._carry_out(object(), config, [plan], "hello", "", True)
    assert seen[-1] == "hello"
