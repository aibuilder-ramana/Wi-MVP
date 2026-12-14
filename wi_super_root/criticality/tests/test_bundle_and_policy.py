"""Bundles, score bands and redaction."""
import json

import pytest

from wi_super_root.criticality.bundle import Bundle, bundle_names, load_bundle
from wi_super_root.criticality.policy import band_for, combine
from wi_super_root.criticality.redact import redact

BASE = load_bundle("criticality/v1.1")


def _values(**changes):
    return {**BASE.model_dump(exclude_none=True), **changes}


@pytest.mark.parametrize("name", bundle_names())
def test_every_released_bundle_loads_and_pins_a_model_version(name):
    bundle = load_bundle(name)
    assert bundle.version == name and bundle.model.startswith("jev-1.")


@pytest.mark.parametrize(("score", "band"), [
    (0.0, "non_critical"), (0.6499, "non_critical"), (0.65, "uncertain"), (0.8499, "uncertain"),
    (0.85, "critical"), (1.0, "critical"), (None, "unknown"),
])
def test_the_band_boundaries(score, band):
    assert band_for(score, BASE.thresholds) == band


def test_a_single_question_score_is_that_questions_probability():
    assert combine(BASE.scoring, {"critical": 0.42}) == 0.42
    with pytest.raises(KeyError):
        combine(BASE.scoring, {"other": 0.42})


def test_logistic_scoring_combines_the_questions():
    bundle = Bundle.model_validate(_values(
        questions={"a": {"instructions": "a?"}, "b": {"instructions": "b?"}},
        scoring={"type": "logistic", "intercept": -2.0, "weights": {"a": 4.0, "b": 0.0}},
    ))
    assert combine(bundle.scoring, {"a": 0.5, "b": 1.0}) == pytest.approx(0.5)
    assert combine(bundle.scoring, {"a": 1.0, "b": 0.0}) > 0.85


@pytest.mark.parametrize("changes", [
    {"version": "not-a-name"},
    {"model": "jev-latest"},
    {"model": "jev-preview"},
    {"scoring": {"type": "single", "question": "missing"}},
    {"scoring": {"type": "logistic", "intercept": 0, "weights": {"missing": 1}}},
    {"thresholds": {"suppress_below": 0.9, "critical": 0.8}},
    {"thresholds": {"suppress_below": 0.0, "critical": 0.8}},
    {"questions": {}},
    {"surprise": 1},
])
def test_an_inconsistent_bundle_is_refused(changes):
    with pytest.raises(ValueError):
        Bundle.model_validate(_values(**changes))


@pytest.mark.parametrize("name", ["../v1.0", "criticality", "criticality/latest", "criticality/v1.0/../v1.1"])
def test_only_proper_bundle_names_are_loaded(name):
    with pytest.raises(ValueError, match="bundle name"):
        load_bundle(name)


def test_a_bundle_must_sit_in_the_folder_it_names(tmp_path):
    folder = tmp_path / "criticality" / "v9.0"
    folder.mkdir(parents=True)
    (folder / "bundle.json").write_text(json.dumps(_values()))
    with pytest.raises(ValueError, match="calls itself"):
        load_bundle("criticality/v9.0", tmp_path)


def test_the_request_is_a_noul_question_over_redacted_state():
    state, questions = BASE.build_request("mail asha@example.com now", ["call +91 98765 43210"])
    assert state == {"prompt": "mail [email] now", "earlier_messages": ["call [number]"]}
    question = questions["critical"]
    assert set(question) == {"type", "instructions", "criteria"} and question["type"] == "noul"
    assert set(question["criteria"]) == {"true", "false"}


def test_a_rubric_goes_in_the_state_and_criteria_are_optional():
    bundle = Bundle.model_validate(_values(rubric="be strict", questions={"critical": {"instructions": "?"}}))
    state, questions = bundle.build_request("x", [])
    assert state["rubric"] == "be strict" and questions == {"critical": {"type": "noul", "instructions": "?"}}
    assert bundle.texts() == ["be strict", "?"]


@pytest.mark.parametrize(("text", "masked"), [
    ("write to a.b+c@mail.co.in please", "write to [email] please"),
    ("see https://example.org/p?id=1 now", "see [link] now"),
    ("my profile is linkedin.com/in/asha-rao", "my profile is [link]"),
    ("ring 408-634-2768", "ring [number]"),
    ("ring (408) 634 2768 today", "ring [number] today"),
    ("account 123456789012", "account [number]"),
    ("passport K1234567", "passport K[number]"),
])
def test_identifiers_are_masked(text, masked):
    assert redact(text) == masked


@pytest.mark.parametrize("text", [
    "meet at 3pm on 2026-11-25", "I owe $4,500 and 12 days remain", "flat 402, floor 4", "version 1.14.0",
])
def test_ordinary_numbers_are_kept(text):
    assert redact(text) == text


# --- what Jev is given: v1.1 unchanged, v1.2 the agent's own window -------------

WINDOW = {"conversation": [("user", "my son is warm, mail me at a@b.co"), ("wi", "Did you take his temperature?")],
          "summary": "- asked about schools", "about_user": "Son is 18 months old. Call 9876543210"}


def test_v1_1_sends_exactly_what_it_did_before_whatever_else_comes():
    state, _ = BASE.build_request("is 39 high?", ["earlier one"], **WINDOW)
    assert state == {"prompt": "is 39 high?", "earlier_messages": ["earlier one"]}


def test_v1_2_sends_the_window_redacted_and_not_the_old_messages():
    bundle = load_bundle("criticality/v1.2")
    assert bundle.inputs == "conversation" and bundle.thresholds == BASE.thresholds and bundle.scoring == BASE.scoring
    state, questions = bundle.build_request("is 39 high?", ["earlier one"], **WINDOW)
    assert set(state) == {"prompt", "conversation", "summary", "about_user"}
    assert state["conversation"] == [{"from": "user", "text": "my son is warm, mail me at [email]"},
                                     {"from": "wi", "text": "Did you take his temperature?"}]
    assert state["about_user"] == "Son is 18 months old. Call [number]" and state["summary"] == "- asked about schools"
    assert "about_user" in questions["critical"]["instructions"]


def test_v1_2_falls_back_to_the_earlier_user_messages_when_no_conversation_is_sent():
    state, _ = load_bundle("criticality/v1.2").build_request("I have to answer them tonight", ["got a job offer from acme"])
    assert state["conversation"] == [{"from": "user", "text": "got a job offer from acme"}]
