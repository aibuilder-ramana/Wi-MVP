"""readiness.py: is a message ready to answer, or must Wi ask first? The
model proposes; code checks every claimed detail against the user's own
words."""
import json
import uuid

import pytest

from wi_super_root.agent.clarify_first import readiness
from wi_super_root.agent.memory.context import Exchange

USER = uuid.uuid4()


def _raw(kind="request", factors=(), urgent=False, action="other"):
    return json.dumps({"kind": kind, "urgent": urgent, "action": action, "factors": list(factors)})


def _factor(name, blocking=True, source=None, quote=None, question=None, slot="other"):
    return {"name": name, "slot": slot, "blocking": blocking, "why": "changes the answer", "source": source,
            "quote": quote, "question": question}


USER_TEXT = "Bachelor party in Dec, from Hyderabad, 6 of us, around 20k each"


def test_a_clear_message_is_ready_with_no_questions():
    check = readiness.parse(_raw(factors=[
        _factor("starting city", source="user", quote="from Hyderabad"),
        _factor("budget", source="user", quote="around 20k each"),
        _factor("vibe", blocking=False, question="What vibe?"),
    ]), USER_TEXT, "")
    assert check.ready and check.missing == []
    assert check.known_details() == "starting city: from Hyderabad; budget: around 20k each"
    assert check.assumptions() == ["vibe"]           # non-blocking: assumed, not asked


def test_only_missing_blocking_details_are_asked_with_no_set_number():
    check = readiness.parse(_raw(factors=[
        _factor("starting city", source="user", quote="from Hyderabad"),
        _factor("budget", question="What's the budget per person?"),
        _factor("vibe", blocking=False, question="What vibe?"),
    ]), USER_TEXT, "")
    assert not check.ready and [f.name for f in check.missing] == ["budget"]
    assert readiness.questions_message(check.missing) == (
        "To get this right for you:\nWhat's the budget per person?\n\n"
        "Reply with your answers, or \"just suggest\" and I'll go ahead."
    )


def test_an_invented_detail_does_not_count_as_known():
    """The model claims the user said a budget; they didn't."""
    check = readiness.parse(_raw(factors=[
        _factor("budget", source="user", quote="50k per person", question="Budget per person?"),
        _factor("days", source="user", quote="3 days", question="How many days?"),
    ]), USER_TEXT, "")
    assert [f.name for f in check.missing] == ["budget", "days"]


def test_quotes_match_whatever_the_case_spacing_or_trailing_punctuation():
    assert readiness.quoted_in("FROM  hyderabad.", USER_TEXT)
    assert not readiness.quoted_in("from Delhi", USER_TEXT)
    assert not readiness.quoted_in("a", USER_TEXT)                  # too short to prove anything


def test_profile_facts_count_only_from_the_profile():
    profile = "Time zone: Asia/Kolkata"
    known = readiness.parse(_raw(factors=[_factor("country", source="profile", quote="Asia/Kolkata")]), USER_TEXT, profile)
    assert known.ready
    claimed = readiness.parse(_raw(factors=[_factor("country", source="user", quote="Asia/Kolkata", question="Where?")]),
                              USER_TEXT, profile)
    assert not claimed.ready                      # the user never wrote it


@pytest.mark.parametrize("kind", ["fact", "chat"])
def test_facts_and_small_talk_are_always_ready(kind):
    check = readiness.parse(_raw(kind, [_factor("when", question="When?")]), USER_TEXT, "")
    assert check.ready and check.kind == kind and check.factors == ()


def test_actions_are_checked_in_the_same_place():
    vague = readiness.parse(_raw("action", [_factor("when", question="When should I remind you?")]), "remind me to call mom", "")
    assert vague.kind == "action" and [f.question for f in vague.missing] == ["When should I remind you?"]
    clear = readiness.parse(_raw("action", [_factor("when", source="user", quote="tomorrow at 9")]),
                            "remind me to call mom tomorrow at 9", "")
    assert clear.ready


def test_at_most_three_questions_and_one_per_missing_detail():
    check = readiness.parse(_raw(factors=[_factor(f"f{i}", question=f"Q{i}?") for i in range(5)]), "", "")
    assert len(check.missing) == 3
    assert readiness.questions_message(check.missing).splitlines()[1:4] == ["1. Q0?", "2. Q1?", "3. Q2?"]


def test_a_blocking_detail_without_a_real_question_is_assumed_not_asked():
    """Live, a made-up fallback sent "What about health concern?"."""
    check = readiness.parse(_raw(factors=[_factor("health concern"), _factor("budget", question="  ")]), "", "")
    assert check.ready and check.missing == []
    assert check.assumptions() == ["health concern", "budget"]


# Ramana's live reports (2026-12-03): each got a nonsense question instead of help.
@pytest.mark.parametrize("message", [
    "hey Wi, Every time I stand up today, the room goes black for a second.",
    "My dad keeps asking what day it is, and this started this morning.",
    "My dog grabbed a handful of grapes from the counter.",
])
def test_a_possible_emergency_is_never_held_up_by_a_question(message):
    raw = _raw("situation", [_factor("dog's health concern", question="What do you want to do about the grapes?")],
               urgent=True)
    check = readiness.parse(raw, message, "", message)
    assert check.urgent and check.ready and check.missing == []
    assert readiness.record(check, "urgent")["urgent"] is True


@pytest.mark.parametrize("kind", ["fact", "chat"])
def test_urgent_is_kept_whatever_the_kind(kind):
    assert readiness.parse(_raw(kind, urgent=True), "", "").urgent


def test_a_situation_is_checked_like_a_request():
    message = "My dog keeps scratching his ears"
    check = readiness.parse(_raw("situation", [_factor("dog's age", question="How old is your dog?")]), message, "",
                            message)
    assert check.kind == "situation" and not check.urgent
    assert [f.question for f in check.missing] == ["How old is your dog?"]


@pytest.mark.parametrize(("action", "slot", "asked"), [
    ("reminder", "when", True),
    ("reminder", "other", False),        # a contact, a title: never blocks a reminder
    ("email", "recipient", True),
    ("email", "message", True),
    ("email", "other", False),
    ("calendar", "what", True),
    ("calendar", "when", True),
    ("food_order", "what", True),
    ("food_order", "other", False),      # cuisine, restaurant: assumed
    ("other", "other", True),            # an action not in the table keeps the model's judgment
])
def test_only_an_actions_required_details_can_block_it(action, slot, asked):
    check = readiness.parse(_raw("action", [_factor("x", question="Which?", slot=slot)], action=action), "", "")
    assert (check.missing != []) is asked


def test_the_required_details_table_covers_every_listed_action():
    assert set(readiness.REQUIRED) | {"other"} == set(readiness.ACTIONS)
    assert all(slots <= set(readiness.SLOTS) for slots in readiness.REQUIRED.values())


def test_the_schema_requires_urgent_action_and_slot():
    schema = readiness.RESPONSE_FORMAT["json_schema"]["schema"]
    assert {"urgent", "action"} <= set(schema["required"])
    assert "situation" in schema["properties"]["kind"]["enum"]
    assert "slot" in schema["properties"]["factors"]["items"]["required"]


async def test_a_failed_or_junk_check_means_ready(monkeypatch):
    class Model:
        def __init__(self, reply):
            self.reply = reply

        def complete(self, *a, **k):
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply

    for reply in (RuntimeError("down"), "not json"):
        monkeypatch.setattr(readiness, "fast_client", lambda usage, r=reply: Model(r))
        check = await readiness.check("where to go?", [], "", user_id=USER)
        assert check.ready and check.kind == "unknown"


async def test_the_check_sees_earlier_messages_and_the_profile(monkeypatch):
    seen = {}

    class Model:
        def complete(self, system, prompt, max_tokens, response_format, temperature):
            seen.update(prompt=prompt, format=response_format, temperature=temperature)
            return _raw(factors=[_factor("starting city", source="user", quote="from Pune")])

    monkeypatch.setattr(readiness, "fast_client", lambda usage: Model())
    earlier = [Exchange("user", "trip in Dec from Pune"), Exchange("wi", "Sounds fun! How many of you?")]
    check = await readiness.check("where should we go?", earlier, "Time zone: Asia/Kolkata", user_id=USER)
    assert check.ready                                         # the quote is in an earlier message
    assert "Time zone: Asia/Kolkata" in seen["prompt"] and "User: trip in Dec from Pune" in seen["prompt"]
    assert "Wi: Sounds fun! How many of you?" in seen["prompt"]       # it knows what Wi asked
    assert seen["format"] == readiness.RESPONSE_FORMAT and seen["temperature"] == 0.0
    assert seen["format"]["json_schema"]["strict"] is True


async def test_a_detail_only_wi_said_is_not_proof(monkeypatch):
    """Only the user's own words count: Wi suggesting Goa is not the user choosing it."""
    class Model:
        def complete(self, *a, **k):
            return _raw(factors=[_factor("destination", source="user", quote="Goa", question="Where to?")])

    monkeypatch.setattr(readiness, "fast_client", lambda usage: Model())
    earlier = [Exchange("user", "plan a beach trip"), Exchange("wi", "Goa or Gokarna?")]
    check = await readiness.check("next month", earlier, "", user_id=USER)
    assert not check.ready and check.missing[0].name == "destination"


def test_the_log_record_has_factor_names_only():
    check = readiness.parse(_raw(factors=[_factor("budget", source="user", quote="around 20k each"),
                                          _factor("days", question="How many days?")]), USER_TEXT, "")
    assert readiness.record(check, "ask") == {"route": "ask", "kind": "request", "urgent": False,
                                              "missing": ["days"], "known": ["budget"]}


def test_quoting_the_whole_request_proves_nothing():
    message = "send an email to my landlord"
    check = readiness.parse(_raw("action", [_factor("email content", source="user", quote=message,
                                                     question="What should the email say?")]), message, "", message)
    assert [f.question for f in check.missing] == ["What should the email say?"]
    short = readiness.parse(_raw("action", [_factor("when", source="user", quote="tomorrow at 9")]),
                            "remind me tomorrow at 9", "", "remind me tomorrow at 9")
    assert short.ready                                   # a real detail inside the request still counts
