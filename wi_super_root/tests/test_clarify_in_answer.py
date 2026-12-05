"""Clarification inside get_answer (agent/tools/answers/clarify/in_answer.py, agent/tools/answers/clarify/topics.py):
the model only reads; code decides what is asked, once, and what is
assumed."""
import json
import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.tools.answers import get_answer_tool as tool_module
from wi_super_root.agent.tools.answers import plan
from wi_super_root.agent.tools.answers.clarify import in_answer, topics
from wi_super_root.agent.tools.answers.criticality import gate as criticality_gate
from wi_super_root.agent.tools.answers.criticality.client import Verdict
from wi_super_root.config import get_settings

USER = uuid.uuid4()
PROFILE = "Lives in Pune, India."

# The plan offer's buttons carry its open item's id (approvals/open_items.py; tests get ref 0123abcd).
OFFER_WITH_IDS = {"text": plan.OFFER_TEXT, "buttons": [{"id": "oi:0123abcd:m", "title": "Make it a plan"},
                                                       {"id": "oi:0123abcd:n", "title": "No thanks"}]}


def _raw(topic="trip", complexity="multi_step", urgent=False, known=(), label="", other=(), answers=False):
    return json.dumps({"topic": topic, "complexity": complexity, "urgent": urgent, "answers_wis_questions": answers,
                       "known": list(known), "other_label": label, "other_questions": list(other)})


def _known(key, quote, source="user"):
    return {"key": key, "quote": quote, "source": source}


# --- the topic table ----------------------------------------------------------

def test_every_topic_is_well_formed():
    assert len(topics.TOPICS) >= 20
    assert len(topics.BY_KEY) == len(topics.TOPICS)                       # unique topic keys
    for topic in topics.TOPICS:
        keys = [q.key for q in topic.questions]
        assert len(keys) == len(set(keys)), topic.key                    # unique detail keys
        assert 1 <= len(keys) <= topics.MAX_QUESTIONS["goal"], topic.key
        assert topic.description and topic.examples, topic.key
        for q in topic.questions:
            assert q.ask.endswith("?") and q.assume, (topic.key, q.key)
            assert not q.ask.lower().startswith("what about"), (topic.key, q.key)
    assert topics.OTHER in topics.KEYS and topics.OTHER not in topics.BY_KEY


def test_the_model_sees_every_topic():
    catalog = topics.catalog()
    assert all(f"- {key}:" in catalog for key in topics.KEYS)


# --- code decides what to ask -------------------------------------------------

def test_asks_the_topics_questions_minus_what_is_known_in_one_message():
    message = "Plan a holiday for my family"
    check = in_answer.parse(_raw(known=[_known("from_where", "Pune", "profile")]), message, PROFILE)
    assert [q.key for q in check.ask] == ["destination", "days", "people", "budget"]
    assert check.known == (("from_where", "Pune"),)
    assert check.questions_message() == (
        "To get this right for you, a few quick questions:\n1. Where would you like to go?\n"
        "2. When, and for how many days?\n3. How many people - any kids or elders?\n4. Rough budget?\n\n"
        "Answer whatever you can, or tap Just suggest - anything you skip, I'll assume and tell you."
    )


def test_a_detail_the_model_claims_but_nobody_wrote_is_not_known():
    check = in_answer.parse(_raw(known=[_known("destination", "Goa"), _known("budget", "50k", "profile")]),
                            "Plan a holiday", PROFILE)
    assert check.known == () and "destination" in [q.key for q in check.ask]


def test_a_known_key_from_another_topic_is_ignored():
    check = in_answer.parse(_raw(known=[_known("ages", "Plan")]), "Plan a holiday", "")
    assert check.known == ()


@pytest.mark.parametrize(("complexity", "asked"), [("instant", 0), ("simple", 1), ("multi_step", 4), ("goal", 6)])
def test_how_many_questions_depends_on_how_big_it_is(complexity, asked):
    check = in_answer.parse(_raw("weight_loss", complexity), "Help me lose weight", "")
    assert len(check.ask) == asked
    assert len(check.ask) + len(check.assumed) == len(topics.BY_KEY["weight_loss"].questions)


def test_one_round_only_after_questions_on_the_same_topic_nothing_is_asked():
    check = in_answer.parse(_raw(known=[_known("destination", "Kerala")], answers=True), "Kerala, 4 days", PROFILE,
                            asked_topic="trip")
    assert check.asked_before and check.ask == ()
    assert [q.key for q in check.assumed] == ["days", "people", "budget", "from_where"]
    note = check.details_note()
    assert note.startswith("[details they gave: destination: Kerala | not given - assume and say so in one line: ")
    assert "budget: mid-range" in note


def test_a_new_message_on_the_same_topic_that_doesnt_answer_is_asked_again():
    """Live 2026-12-04: questions went unanswered, 40 minutes later "want to prepare for system design" was taken
    as the answer and got a plan built only on assumptions."""
    check = in_answer.parse(_raw("interview_prep", "goal", answers=False), "want to prepare for system design", "",
                            asked_topic="interview_prep")
    assert not check.asked_before and len(check.ask) == 5


def test_the_model_sees_wis_previous_questions(monkeypatch):
    seen = {}

    class Model:
        def complete(self, system, user, *a, **k):
            seen["prompt"] = user
            return _raw("interview_prep", "goal", answers=True)

    monkeypatch.setattr(in_answer, "fast_client", lambda usage: Model())
    asked = ToolMessage("q", tool_call_id="t", name="get_answer",
                        artifact={"kind": "clarify", "text": "1. When is the interview?", "topic": "interview_prep"})
    messages = [HumanMessage("plan for system design"), asked, AIMessage("q"), HumanMessage("in 3 weeks")]
    import asyncio
    check = asyncio.run(in_answer.check("system design plan", "", {"messages": messages}, user_id=USER))
    assert "Questions Wi asked recently: 1. When is the interview?" in seen["prompt"]
    assert check.asked_before


def test_questions_on_a_different_topic_before_do_not_stop_new_ones():
    check = in_answer.parse(_raw("health_insurance"), "which health insurance?", "", asked_topic="trip")
    assert not check.asked_before and len(check.ask) == 4


def test_a_possible_emergency_is_answered_first_and_asked_after():
    message = "My dog grabbed a handful of grapes from the counter"
    raw = _raw("pet_care", "simple", urgent=True, known=[_known("pet", "My dog")])
    check = in_answer.parse(raw, message, "")
    assert check.urgent and check.ask == ()
    assert [q.key for q in check.follow_ups] == ["what_since", "other_signs"]
    assert check.details_note().startswith("[possible emergency | details they gave: pet: My dog")
    assert check.follow_up_text().startswith("To help further: What's happening")


def test_other_uses_the_models_questions_without_what_about_and_logs_a_label():
    other = [{"key": "country", "ask": "Which country?", "assume": "France"},
             {"key": "x", "ask": "What about health concern?", "assume": "-"},
             {"key": "when", "ask": "When do you travel?", "assume": "next month"},
             {"key": "why", "ask": "Why are you going?", "assume": "tourism"},
             {"key": "extra", "ask": "A fourth?", "assume": "-"}]
    check = in_answer.parse(_raw("other", label="visa application", other=other), "Schengen visa?", "")
    assert [q.ask for q in check.ask] == ["Which country?", "When do you travel?"]   # max 3, "What about" dropped
    assert check.record()["other_label"] == "visa application"


def test_an_unknown_topic_counts_as_other_and_a_label_only_for_other():
    check = in_answer.parse(_raw("astrology", label="x"), "?", "")
    assert check.topic == topics.OTHER
    assert in_answer.parse(_raw("trip", label="trip label"), "?", "").other_label == ""


def test_the_log_has_names_and_counts_never_words():
    record = in_answer.parse(_raw(known=[_known("destination", "Kerala")]), "Kerala trip", "").record()
    assert record == {"topic": "trip", "complexity": "multi_step", "urgent": False, "asked": 4, "assumed": 0,
                      "known": ["destination"], "asked_before": False, "other_label": ""}


def test_a_single_question_is_not_numbered():
    check = in_answer.parse(_raw("school_choice", "simple"), "which school?", "")
    assert check.questions_message().splitlines()[1] == "Your child's age or grade?"


def test_previous_questions_look_back_a_few_turns():
    """Answers after one other message in between still count; after LOOK_BACK_TURNS they don't."""
    asked = ToolMessage("q", tool_call_id="t", name="get_answer", artifact={"kind": "clarify", "topic": "trip"})
    start = [HumanMessage("plan a trip"), asked, AIMessage("q")]
    assert in_answer.previous_clarify_topic([*start, HumanMessage("Kerala")]) == "trip"
    one_between = [*start, HumanMessage("what's 2+2"), AIMessage("4"), HumanMessage("Kerala")]
    assert in_answer.previous_clarify_topic(one_between) == "trip"
    many = [*start] + [m for i in range(in_answer.LOOK_BACK_TURNS) for m in (HumanMessage(f"m{i}"), AIMessage("x"))]
    assert in_answer.previous_clarify_topic([*many, HumanMessage("Kerala")]) is None
    assert in_answer.previous_clarify_topic([HumanMessage("hi")]) is None


async def test_a_failed_model_call_means_no_questions(monkeypatch):
    class Broken:
        def complete(self, *a, **k):
            raise RuntimeError("down")
    monkeypatch.setattr(in_answer, "fast_client", lambda usage: Broken())
    assert await in_answer.check("plan a trip", "", {"messages": []}, user_id=USER) is None


@pytest.mark.parametrize(("mode", "demo", "on"), [
    ("off", True, False), ("all", False, True), ("demo", True, True), ("demo", False, False),
])
def test_enabled_for(monkeypatch, mode, demo, on):
    monkeypatch.setattr(get_settings().agent, "clarify_in_answer", mode)
    flags = in_answer.get_data_access_settings().feature_flags
    monkeypatch.setattr(type(flags), "is_demo_phone", lambda self, number: demo)
    assert in_answer.enabled_for("910000000000") is on


def test_it_is_on_by_default():
    assert get_settings().agent.__class__().clarify_in_answer == "all"


def test_quotes_match_whatever_the_case_spacing_or_punctuation():
    assert in_answer.quoted_in("  KERALA, ", "trip to   kerala in Jan")
    assert not in_answer.quoted_in("Goa", "trip to Kerala") and not in_answer.quoted_in("a", "a trip")


# --- inside get_answer --------------------------------------------------------

CONFIG = {"configurable": {"user_id": USER, "from_number": "910000000000"}}
STATE = {"profile": PROFILE, "messages": [HumanMessage("Plan a holiday for my family")]}


@pytest.fixture
def world(monkeypatch):
    seen = {"research": [], "quick": [], "checked": [], "check": None, "score": 0.9, "scored": [], "check_ins": []}

    async def classify_turn(question, about_user=""):
        seen["scored"].append(question)
        return Verdict("r", "ok", "critical", seen["score"])

    async def check_in(user_id, from_number, question, request_key):
        seen["check_ins"].append(question)
        return "Done - every Monday at 9:00 I'll check in on your plan."

    async def research(question, details, user_id):
        seen["research"].append((question, details))
        return "*Steps*\n1. Go"

    async def quick(question, *, user_id, tz_name, about_user):
        seen["quick"].append(about_user)
        return "Goa"

    async def check(question, details, state, *, user_id):
        seen["checked"].append(question)
        return seen["check"]

    monkeypatch.setattr(criticality_gate, "classify_turn", classify_turn)
    monkeypatch.setattr(tool_module._research, "research", research)
    monkeypatch.setattr(tool_module.web_search, "quick_answer", quick)
    monkeypatch.setattr(in_answer, "check", check)
    monkeypatch.setattr(in_answer, "enabled_for", lambda number: True)
    monkeypatch.setattr(get_settings().agent, "research_threshold", 0.85)
    monkeypatch.setattr(tool_module.plan, "weekly_check_in", check_in)
    return seen


async def _get_answer(question="Plan a holiday for my family", details="", make_plan=False):
    return await tool_module.get_answer.coroutine(question=question, details=details, config=CONFIG, state=STATE,
                                                  make_plan=make_plan)


async def test_missing_details_are_asked_once_and_sent_as_they_are(world):
    world["check"] = in_answer.parse(_raw(), "Plan a holiday for my family", PROFILE)
    text, artifact = await _get_answer()
    assert artifact == {"kind": in_answer.CLARIFY_ARTIFACT_KIND, "text": text, "topic": "trip",
                        "buttons": [{"id": "oi:0123abcd:s", "title": "Just suggest"}]}   # carries its item id
    assert text.startswith("To get this right for you") and world["research"] == []
    assert world["scored"] == []                          # no score before the questions: clarification comes first


async def test_after_the_answers_research_gets_what_to_assume(world):
    world["check"] = in_answer.parse(_raw(known=[_known("destination", "Kerala")], answers=True), "Kerala", PROFILE,
                                     "trip")
    text, artifact = await _get_answer("Plan a family holiday to Kerala")
    assert artifact == {"kind": tool_module.RESEARCH_ARTIFACT_KIND, "text": text,
                        "question": "Plan a family holiday to Kerala", "follow_up": OFFER_WITH_IDS}
    assert world["scored"] == ["Plan a family holiday to Kerala"]   # scored once, on the complete question
    details = world["research"][0][1]
    assert details.startswith("[details they gave: destination: Kerala | not given - assume and say so")


async def test_an_emergency_gets_research_then_the_follow_up_questions(world):
    raw = _raw("pet_care", "simple", urgent=True, known=[_known("pet", "My dog")])
    world["check"] = in_answer.parse(raw, "My dog grabbed grapes", "")
    text, _ = await _get_answer("My dog grabbed grapes")
    assert world["research"][0][1].startswith("[possible emergency")
    assert text.startswith("*Steps*") and text.endswith("Any other signs - eating, energy, vomiting?")


async def test_clarification_runs_whatever_the_score_a_low_score_still_asks(world):
    world["score"] = 0.3
    world["check"] = in_answer.parse(_raw(), "Plan a holiday for my family", PROFILE)
    text, artifact = await _get_answer()
    assert artifact["kind"] == in_answer.CLARIFY_ARTIFACT_KIND and world["checked"] == ["Plan a holiday for my family"]


async def test_a_simple_fact_asks_nothing_and_gets_no_plan_offer(world):
    world["score"] = 0.2
    world["check"] = in_answer.parse(_raw("other", "instant"), "best time to visit Goa?", "")
    assert await _get_answer("best time to visit Goa?") == ("Goa", None)


async def test_a_low_score_goal_gets_the_quick_answer_and_still_the_plan_offer(world):
    world["score"] = 0.3                                                # no research
    world["check"] = in_answer.parse(_raw("interview_prep", "goal", answers=True), "x", "", "interview_prep")
    text, artifact = await _get_answer("prepare for system design interviews")
    assert artifact == {"kind": tool_module.ANSWER_ARTIFACT_KIND, "text": "Goa",
                        "question": "prepare for system design interviews",
                        "follow_up": OFFER_WITH_IDS}
    assert "not given - assume and say so" in world["quick"][0]


async def test_make_it_a_plan_researches_whatever_the_score_and_sets_a_weekly_check_in(world):
    world["score"] = 0.3
    world["check"] = in_answer.parse(_raw("interview_prep", "goal"), "make it a plan", "")      # would ask...
    text, artifact = await _get_answer("System design interview plan", make_plan=True)
    assert artifact["kind"] == tool_module.RESEARCH_ARTIFACT_KIND and "follow_up" not in artifact  # ...but doesn't
    assert world["check_ins"] == ["System design interview plan"]
    assert text.endswith("every Monday at 9:00 I'll check in on your plan.")


async def test_no_plan_offer_for_an_emergency(world):
    raw = _raw("pet_care", "simple", urgent=True)
    world["check"] = in_answer.parse(raw, "My dog grabbed grapes", "")
    _, artifact = await _get_answer("My dog grabbed grapes")
    assert "follow_up" not in artifact


async def test_no_check_result_answers_as_before(world):
    text, artifact = await _get_answer()
    assert artifact["kind"] == tool_module.RESEARCH_ARTIFACT_KIND
    assert world["research"][0][1] == f"about the user: {PROFILE}"          # no note added


def test_the_questions_are_sent_verbatim_not_rephrased_by_the_agent():
    questions = ToolMessage("q", tool_call_id="t", name="get_answer",
                            artifact={"kind": in_answer.CLARIFY_ARTIFACT_KIND, "text": "1. Where?", "topic": "trip"})
    result = {"messages": [HumanMessage("plan a trip"), questions, AIMessage("Sure! Where would you like to go?")]}
    assert graph_module.reply_from_result(result).text == "1. Where?"


# --- one set of questions per turn (live 2026-12-04: the agent called get_answer twice) ---

def _questions(text="1. When?", tool_call_id="t1"):
    return ToolMessage("q", tool_call_id=tool_call_id, name="get_answer",
                       artifact={"kind": in_answer.CLARIFY_ARTIFACT_KIND, "text": text, "topic": "interview_prep"})


def test_asked_this_turn_looks_only_at_the_current_turn():
    assert in_answer.asked_this_turn([HumanMessage("plan it"), _questions()])
    assert not in_answer.asked_this_turn([HumanMessage("plan it"), _questions(), AIMessage("q"), HumanMessage("in 3 weeks")])
    assert not in_answer.asked_this_turn([])


async def test_a_second_call_in_the_same_turn_asks_nothing_and_researches_nothing(world, monkeypatch):
    state = {"profile": PROFILE, "messages": [HumanMessage("can you create a plan for it"), _questions()]}
    text, artifact = await tool_module.get_answer.coroutine(question="system design plan", details="", config=CONFIG,
                                                            state=state)
    assert (text, artifact) == (tool_module.ALREADY_ASKED, None)
    assert world["checked"] == [] and world["research"] == [] and world["quick"] == []


def test_the_same_questions_twice_in_a_turn_go_out_once():
    result = {"messages": [HumanMessage("can you create a plan for it"), _questions("1. When?", "t1"),
                           _questions("1. When?", "t2"), AIMessage("")]}
    assert [m.text for m in graph_module.reply_from_result(result).messages] == ["1. When?"]


def test_only_the_first_set_of_questions_goes_out_even_if_worded_differently():
    result = {"messages": [HumanMessage("plan it"), _questions("1. When is it?", "t1"),
                           _questions("1. What date?", "t2"), AIMessage("")]}
    assert [m.text for m in graph_module.reply_from_result(result).messages] == ["1. When is it?"]


def test_different_ready_made_replies_in_a_turn_still_all_go_out():
    reminder = ToolMessage("r", tool_call_id="t3", name="manage_reminders",
                           artifact={"kind": graph_module.REMINDER_ARTIFACT_KIND, "text": "Reminder set."})
    result = {"messages": [HumanMessage("x"), reminder, _questions("1. When?", "t4"), AIMessage("")]}
    assert [m.text for m in graph_module.reply_from_result(result).messages] == ["Reminder set.", "1. When?"]



# --- buttons: the plan offer goes out as its own message, taps come back as words ---

def test_the_plan_offer_is_its_own_message_with_buttons():
    answer = ToolMessage("a", tool_call_id="t", name="get_answer", artifact={
        "kind": tool_module.ANSWER_ARTIFACT_KIND, "text": "Here's how to prepare...",
        "follow_up": plan.offer("goal", False, False)})
    reply = graph_module.reply_from_result({"messages": [HumanMessage("prepare for system design"), answer]})
    assert [m.text for m in reply.messages] == ["Here's how to prepare...", plan.OFFER_TEXT]
    assert [b["title"] for b in reply.messages[1].buttons] == ["Make it a plan", "No thanks"]


def test_button_titles_fit_whatsapp():
    for button in (plan.JUST_SUGGEST, plan.MAKE_PLAN, plan.NO_PLAN):
        assert len(button["title"]) <= 20 and len(button["id"]) <= 256
    assert set(plan.TAP_MESSAGES) == {plan.JUST_SUGGEST["id"], plan.MAKE_PLAN["id"], plan.NO_PLAN["id"]}


def test_the_settings_never_print_api_keys():
    shown = repr(get_settings().agent)
    assert "openai_api_key" not in shown and "exa_api_key" not in shown and "anthropic_api_key" not in shown
