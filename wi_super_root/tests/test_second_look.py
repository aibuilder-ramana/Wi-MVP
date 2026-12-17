"""The second look's own model call (agent/reply/second_look.py, W-020):
the verdict it parses, and that any failure keeps the router's reading."""
import uuid
from types import SimpleNamespace

import pytest

from wi_common.db.models import PendingActionStatus
from wi_super_root.agent.reply import second_look
from wi_super_root.agent.waiting.store import AWAITING_KIND

ITEM = SimpleNamespace(kind=AWAITING_KIND, status=PendingActionStatus.PENDING,
                       payload={"question": "What should the email say?", "action": "send the email",
                                "request": "send an email to me@example.test", "needs": ["body"]})


@pytest.fixture
def model(monkeypatch):
    """The real verdict (the shared setup stubs it), with the model faked."""
    import importlib
    real = importlib.reload(second_look)
    seen = {}

    async def acomplete(client, system, prompt, *a, **k):
        seen["prompt"] = prompt
        if isinstance(seen.get("reply"), Exception):
            raise seen["reply"]
        return seen["reply"]

    monkeypatch.setattr(real, "fast_client", lambda usage: object())
    monkeypatch.setattr(real, "acomplete", acomplete)
    return real, seen


@pytest.mark.parametrize(("reply", "verdict"), [
    ('{"verdict": "request"}', "request"), ('{"verdict": "unsure"}', "unsure"), ('{"verdict": "content"}', "content"),
    ('{"verdict": "maybe"}', "content"), ("not json", "content"), (RuntimeError("model down"), "content"),
])
async def test_the_verdict_and_every_failure_keeps_the_routers_reading(model, reply, verdict):
    real, seen = model
    seen["reply"] = reply
    assert await real.verdict("i have a acne problem what should i do with that.", ITEM, user_id=uuid.uuid4()) == verdict


async def test_the_model_sees_what_wi_asked_and_the_reply(model):
    real, seen = model
    seen["reply"] = '{"verdict": "request"}'
    await real.verdict("i have a acne problem", ITEM, user_id=uuid.uuid4())
    assert 'Wi asked: "What should the email say?"' in seen["prompt"] and 'Their reply: "i have a acne problem"' in seen["prompt"]


def test_the_eval_cases_are_well_formed():
    from wi_super_root import evals_second_look as evals

    verdicts = {second_look.CONTENT, second_look.REQUEST, second_look.UNSURE}
    assert len({c.name for c in evals.CASES}) == len(evals.CASES)
    assert any("acne" in c.said for c in evals.CASES)                    # the live case is covered
    for case in evals.CASES:
        assert case.said and case.ok and set(case.ok) <= verdicts


async def test_a_message_resent_after_the_check_is_something_new(monkeypatch):
    """Live 2026-12-18: Wi asked "your answer, or something new?" about a LinkedIn link; the
    user sent the link again and it became an old email's text. The same words again mean new."""
    from types import SimpleNamespace

    from wi_super_root.agent.reply import handle
    from wi_super_root.agent.waiting import store as pending

    seen = []

    async def after_check(user_id, check, code, config):
        seen.append(code)
        return handle.Plan()

    monkeypatch.setattr(handle, "_after_check", after_check)
    check = SimpleNamespace(kind=pending.REPLY_CHECK_KIND, payload={"message": "https://www.linkedin.com/in/me/"})
    await handle._check_answer(None, check, pending.FOR_THAT_ANSWER, "", {}, "https://www.linkedin.com/in/me")
    await handle._check_answer(None, check, pending.FOR_THAT_ANSWER, "", {}, "yes, put that in the email")
    assert seen == [pending.NEW_THING_ANSWER, pending.FOR_THAT_ANSWER]
