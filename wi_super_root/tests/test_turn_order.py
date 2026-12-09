"""WhatsApp turns (pipeline._answer_via_agent): one person's messages are
answered one at a time and in order; a slow answer gets a "still working"
note first; a stuck one is stopped with an apology. Every message gets a
reply."""
import asyncio

import pytest

from wi_super_root.config import get_settings
from wi_super_root.whatsapp import turns as pipeline
from wi_super_root.whatsapp.reply import AgentReply


@pytest.fixture
def world(monkeypatch):
    """A fake agent (delay per message text) and a log of what was sent, in order."""
    sent: list[tuple[str, str]] = []
    delays: dict[str, float] = {}
    started: list[str] = []

    async def produce(turn, outcome):
        started.append(turn.body)
        await asyncio.sleep(delays.get(turn.body, 0))
        if turn.body == "boom":
            raise RuntimeError("model down")
        outcome.agent_reply = AgentReply.from_text(f"answer to {turn.body}")
        outcome.answer = outcome.agent_reply.text

    async def send_reply(send_fn, _buttons, to, reply, confirm_fn=None):
        await asyncio.to_thread(send_fn, to, reply.text)

    async def record(*args, **kwargs):
        return None

    monkeypatch.setattr(pipeline, "_produce_answer", produce)
    monkeypatch.setattr(pipeline, "send_agent_reply", send_reply)
    monkeypatch.setattr(pipeline, "_record_agent_event", record)
    agent = get_settings().agent
    monkeypatch.setattr(agent, "still_working_seconds", 0.2)
    monkeypatch.setattr(agent, "turn_timeout_seconds", 1.0)

    def send(to, text):
        sent.append((to, text))
        return "wamid"

    return sent, delays, started, send


async def _say(send, number, body):
    await pipeline._answer_via_agent(number, body, send)


async def test_a_quick_second_message_is_answered_after_the_first(world):
    """The reported bug: message 1 is slow, message 2 arrives; both replies
    used to arrive together or out of order."""
    sent, delays, started, send = world
    delays["first"] = 0.15
    first = asyncio.create_task(_say(send, "111", "first"))
    await asyncio.sleep(0.02)
    second = asyncio.create_task(_say(send, "111", "second"))
    await asyncio.gather(first, second)
    assert started == ["first", "second"]                       # the second waited for the first
    assert [t for _, t in sent] == ["answer to first", "answer to second"]


async def test_messages_that_wait_behind_a_turn_are_answered_together_in_order(world):
    """W-008: everything sent while the first answer was being written gets
    one reply, with the messages in the order they came."""
    sent, delays, _, send = world
    delays.update({"m0": 0.1})
    tasks = []
    for i in range(4):
        tasks.append(asyncio.create_task(_say(send, "111", f"m{i}")))
        await asyncio.sleep(0.01)
    await asyncio.gather(*tasks)
    assert [t for _, t in sent] == ["answer to m0", "answer to m1\nm2\nm3"]


async def test_different_people_are_not_held_up_by_each_other(world):
    sent, delays, _, send = world
    delays["slow"] = 0.3
    slow = asyncio.create_task(_say(send, "111", "slow"))
    await asyncio.sleep(0.02)
    await asyncio.wait_for(_say(send, "222", "fast"), timeout=0.2)   # finishes while 111 is still busy
    assert sent == [("222", "answer to fast")]
    await slow


async def test_a_slow_answer_gets_one_still_working_note_first(world):
    sent, delays, _, send = world
    delays["slow"] = 0.5
    await _say(send, "111", "slow")
    assert [t for _, t in sent] == [pipeline.STILL_WORKING_MESSAGE, "answer to slow"]


async def test_a_quick_answer_gets_no_note(world):
    sent, _, _, send = world
    await _say(send, "111", "quick")
    await asyncio.sleep(0.3)                                      # past still_working_seconds
    assert [t for _, t in sent] == ["answer to quick"]


async def test_a_stuck_answer_is_stopped_with_an_apology_and_the_next_message_still_runs(world):
    sent, delays, _, send = world
    delays["stuck"] = 10
    stuck = asyncio.create_task(_say(send, "111", "stuck"))
    await asyncio.sleep(0.02)
    after = asyncio.create_task(_say(send, "111", "after"))
    await asyncio.gather(stuck, after)
    assert [t for _, t in sent] == [pipeline.STILL_WORKING_MESSAGE, pipeline.TOO_SLOW_MESSAGE, "answer to after"]


async def test_a_failure_still_gets_a_reply_and_does_not_block_the_next(world):
    sent, _, _, send = world
    await _say(send, "111", "boom")
    await _say(send, "111", "next")
    assert [t for _, t in sent] == [pipeline.SOMETHING_WENT_WRONG, "answer to next"]


async def test_a_note_already_being_sent_lands_before_the_answer(world, monkeypatch):
    """The answer is ready while the 'still working' send is in flight: the
    answer waits for it, so the note never arrives after the answer."""
    sent, delays, _, _ = world
    delays["edge"] = 0.25                                         # ready during the note's slow send

    def slow_send(to, text):
        if text == pipeline.STILL_WORKING_MESSAGE:
            import time
            time.sleep(0.15)
        sent.append((to, text))
        return "wamid"

    await _say(slow_send, "111", "edge")
    assert [t for _, t in sent] == [pipeline.STILL_WORKING_MESSAGE, "answer to edge"]


async def test_finished_numbers_are_forgotten(world):
    _, _, _, send = world
    await _say(send, "111", "one")
    assert "111" not in pipeline._turn_locks and "111" not in pipeline._turn_waiters


async def test_no_note_when_sleep_is_instant(world, monkeypatch):
    """Other tests make asyncio.sleep instant to skip chunk delays; a quick
    answer must still get no 'still working' note."""
    sent, _, _, send = world

    async def instant(_seconds):
        return None

    monkeypatch.setattr(pipeline.asyncio, "sleep", instant)
    for i in range(20):
        await _say(send, "111", f"q{i}")
    assert pipeline.STILL_WORKING_MESSAGE not in [t for _, t in sent]
