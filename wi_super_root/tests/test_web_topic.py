"""The web chat's topic check (agent/reply/topic.py): new only when the model
is sure, and every failure keeps the message in its chat."""
import importlib
import uuid

import pytest

from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.agent.reply import topic

RECENT = [Exchange("user", "What should my child major in?"), Exchange("wi", "A few quick questions: ...")]


@pytest.fixture
def model(monkeypatch):
    """The real check (the shared setup stubs it), with the model faked."""
    real = importlib.reload(topic)
    seen: dict = {}

    async def acomplete(client, system, prompt, *a, **k):
        seen["prompt"] = prompt
        seen["calls"] = seen.get("calls", 0) + 1
        if isinstance(seen.get("reply"), Exception):
            raise seen["reply"]
        return seen["reply"]

    monkeypatch.setattr(real, "fast_client", lambda usage: object())
    monkeypatch.setattr(real, "acomplete", acomplete)
    return real, seen


@pytest.mark.parametrize(("reply", "new", "title"), [
    ('{"topic": "new", "sure": 95, "title": "  \\"Goa  trip in March\\" "}', True, "Goa trip in March"),
    ('{"topic": "new", "sure": 60, "title": "Goa trip"}', False, ""),          # not sure enough: stays
    ('{"topic": "same", "sure": 99, "title": ""}', False, ""),
    ('{"topic": "maybe", "sure": 99, "title": "x"}', False, ""),
    ("not json", False, ""),
    (RuntimeError("model down"), False, ""),
])
async def test_new_only_when_sure_and_any_failure_stays(model, reply, new, title):
    real, seen = model
    seen["reply"] = reply
    found = await real.decide("plan a goa trip", "What should my child major in?", RECENT, user_id=uuid.uuid4())
    assert (found.new, found.title) == (new, title)


async def test_the_model_sees_the_chats_name_its_last_words_and_the_message(model):
    real, seen = model
    seen["reply"] = '{"topic": "same", "sure": 90, "title": ""}'
    await real.decide("what about economics?", "What should my child major in?", RECENT, user_id=uuid.uuid4())
    prompt = seen["prompt"]
    assert '"What should my child major in?"' in prompt and "Wi: A few quick questions" in prompt
    assert 'The user\'s new message: "what about economics?"' in prompt


async def test_an_empty_chat_or_message_asks_nothing(model):
    real, seen = model
    assert await real.decide("hi", "New problem", [], user_id=uuid.uuid4()) == real.SAME
    assert await real.decide("  ", "x", RECENT, user_id=uuid.uuid4()) == real.SAME
    assert "calls" not in seen


def test_the_eval_cases_are_well_formed():
    from wi_super_root import evals_topic as evals

    assert len({c.name for c in evals.CASES}) == len(evals.CASES)
    assert any(c.name.startswith("live:") and not c.new for c in evals.CASES)     # the live answers stay
    assert {c.new for c in evals.CASES} == {True, False}
    for case in evals.CASES:
        assert case.said.strip() and case.chat[0] and case.chat[1]
