"""Covers the grounding self-check added this session (see
wi_consumers/wi_rag/answer/helpers.py's _find_ungrounded_names and its use
inside synthesize_grounded_answer's retry loop) - the mechanism meant to
catch a confidently-stated name that doesn't actually appear anywhere in
the retrieved facts, the exact failure mode found in golden-dataset
testing (fabricated names like "Isabella Phillips" alongside real ones).
"""
import json
import uuid
from types import SimpleNamespace

from wi_rag.answer import helpers as helpers_module


def test_a_real_name_present_in_facts_is_not_flagged():
    facts = ["Deepa Patel paid ₹500 to Zomato"]
    answer = "Deepa Patel spent money on Zomato."

    assert helpers_module._find_ungrounded_names(answer, facts, [], [], []) == []


def test_a_wholly_invented_name_is_flagged():
    facts = ["Deepa Patel paid ₹500 to Zomato"]
    answer = "Isabella Phillips also spent money there."

    ungrounded = helpers_module._find_ungrounded_names(answer, facts, [], [], [])

    assert "Isabella" in ungrounded
    assert "Phillips" in ungrounded


def test_second_person_pronouns_never_get_flagged():
    """Regression guard: "You"/"Your" appear in almost every phrased
    answer (second person) and will never appear in fact text about
    OTHER people - without this exclusion, nearly every real answer
    would trigger a false-positive retry."""
    facts = ["Deepa Patel paid ₹500 to Zomato"]
    answer = "You spent money via Deepa Patel's help. Your total was noted."

    assert helpers_module._find_ungrounded_names(answer, facts, [], [], []) == []


def test_month_and_weekday_names_never_get_flagged():
    facts = ["Deepa Patel paid ₹500 to Zomato on a Monday in September"]
    answer = "This happened on Monday in September."

    assert helpers_module._find_ungrounded_names(answer, facts, [], [], []) == []


def _settings():
    return SimpleNamespace(
        llm=SimpleNamespace(provider="offline", model="m", api_key="", base_url=""),
        query=SimpleNamespace(
            synthesize_max_tokens=300, llm_temperature=0.0, synthesize_max_attempts=3,
        ),
    )


async def _fake_to_thread(fn, *args):
    return fn(*args)


def _structured(headline, bullets=None):
    return json.dumps({"headline": headline, "bullets": bullets or [], "caveat": None})


async def test_retries_once_on_a_fabricated_name_then_returns_the_grounded_retry(monkeypatch):
    responses = iter([
        _structured("Isabella Phillips also spent money."),  # fabricated - must retry
        _structured("Deepa Patel spent money."),  # grounded - should be returned
    ])

    monkeypatch.setattr(helpers_module, "get_settings", lambda: _settings())
    fake_client = SimpleNamespace(complete=lambda *a, **k: next(responses))
    monkeypatch.setattr(helpers_module, "_default_client", lambda *a, **k: fake_client)
    monkeypatch.setattr(helpers_module.asyncio, "to_thread", _fake_to_thread)

    answer = await helpers_module.synthesize_grounded_answer(
        "who spent money?", ["Deepa Patel paid ₹500 to Zomato"], [], [], user_id=uuid.uuid4(),
    )

    assert answer == "Deepa Patel spent money."


async def test_gives_up_and_returns_none_if_every_attempt_is_ungrounded(monkeypatch):
    monkeypatch.setattr(helpers_module, "get_settings", lambda: _settings())
    fake_client = SimpleNamespace(
        complete=lambda *a, **k: _structured("Isabella Phillips also spent money.")
    )
    monkeypatch.setattr(helpers_module, "_default_client", lambda *a, **k: fake_client)
    monkeypatch.setattr(helpers_module.asyncio, "to_thread", _fake_to_thread)

    answer = await helpers_module.synthesize_grounded_answer(
        "who spent money?", ["Deepa Patel paid ₹500 to Zomato"], [], [], user_id=uuid.uuid4(),
    )

    assert answer is None
