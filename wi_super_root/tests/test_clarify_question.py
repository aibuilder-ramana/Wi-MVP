"""Clarification inside get_answer (agent/clarify/question.py):
the model understands THIS question and says, for each missing fact, how
the answer changes and how costly a wrong guess is; code decides what is
asked (only costly guesses), once, and what is assumed. No live model calls."""
import json
import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.answers import plan
from wi_super_root.agent.answers import plan as answer_plan
from wi_super_root.agent.answers import run as answers_run
from wi_super_root.agent.answers.criticality import gate as criticality_gate
from wi_super_root.agent.answers.criticality.client import Verdict
from wi_super_root.agent.answers.write import research as answer_research
from wi_super_root.agent.answers.write import web_search as answer_web_search
from wi_super_root.agent.clarify import question as clarify_question
from wi_super_root.agent.tools.answers import get_answer_tool as tool_module
from wi_super_root.agent.waiting import open_items
from wi_super_root.config import get_settings

USER = uuid.uuid4()
PROFILE = "Lives in Pune, India."



def _m(fact, changes, cost, ask, assume, options=()):
    return {"fact": fact, "changes_answer": changes, "cost_if_wrong": cost, "ask": ask, "options": list(options),
            "assume": assume}


TRIP = [_m("destination", "flips", "medium", "Where would you like to go?", "2-3 options within easy reach",
           ("Beach", "Hills", "Abroad")),
        _m("days", "flips", "medium", "When, and for how many days?", "a 3-day weekend"),
        _m("people", "detail", "medium", "How many people - any kids or elders?", "2 adults"),
        _m("budget", "detail", "medium", "Rough budget?", "mid-range")]
PET = [_m("what_since", "flips", "high", "What's happening right now, and since when?", "just now"),
       _m("other_signs", "flips", "high", "Any other signs - eating, energy, vomiting?", "none yet"),
       _m("weight", "detail", "medium", "How much does your dog weigh?", "a medium-sized dog")]


def _raw(kind="family trip", complexity="multi_step", urgent=False, known=(), missing=TRIP, answers=False,
         stakes=False, canonical="", relation="new", intent="other"):
    return json.dumps({"canonical_question": canonical, "relation": relation, "intent": intent,
                       "kind": kind, "complexity": complexity, "urgent": urgent, "high_stakes": stakes,
                       "answers_wis_questions": answers, "known": list(known), "missing": list(missing)})


def _known(fact, quote, source="user", says=""):
    return {"fact": fact, "quote": quote, "source": source, "says": says}


def test_what_i_know_is_said_in_a_few_words_not_their_sentence_back():
    # Live run, 2026-12-31: "vegetarian: I'm vegetarian, by the way." read badly.
    check = clarify_question.parse(
        _raw("dinner ideas", "simple", known=[_known("diet", "I'm vegetarian, by the way", says="vegetarian"),
                                              _known("city", "Pune")], missing=()),
        "I'm vegetarian, by the way. Dinner ideas in Pune?", "")
    assert check.shown_block() == "*What I know about you:* vegetarian; city: Pune"
    assert "diet: I'm vegetarian, by the way" in check.details_note()      # the answer still gets their words


# --- code decides what to ask -------------------------------------------------

def test_only_costly_guesses_are_asked_in_one_message_the_rest_assumed():
    check = clarify_question.parse(_raw(known=[_known("from_where", "Pune", "profile")]), "Plan a holiday for my family",
                            PROFILE)
    assert [q.key for q in check.ask] == ["destination", "days"]                 # flips x medium = 6
    assert [q.key for q in check.assumed] == ["people", "budget"]                # detail x medium = 2: assumed, said
    assert check.known == (("from_where", "Pune"),)
    assert check.questions_message() == (
        "To get this right for you, a few quick questions:\n1. Where would you like to go? (Beach / Hills / Abroad)\n"
        "2. When, and for how many days?\n\n"
        "Answer whatever you can, or tap Just suggest - anything you skip, I'll assume and tell you."
    )


def test_a_question_answerable_on_a_sensible_assumption_asks_nothing():
    """Live 2026-12-05: "can losses of stocks sold this year offset my capital gains?" was asked about
    salary and tax regime - a fixed tax list that had nothing to do with the question. Now the country
    comes from the profile, and nothing missing is costly to guess: answer now, say what was assumed."""
    profile = "Time zone: America/New_York"
    raw = _raw("tax on investments", "simple",
               known=[_known("country", "America/New_York", "profile"),
                      _known("has_losses", "losses of stocks sold during this year")],
               missing=[_m("amounts", "detail", "low", "Roughly how much in gains and losses?", "illustrative numbers"),
                        _m("holding_period", "detail", "low", "Short-term or long-term?", "both, netted in order")])
    check = clarify_question.parse(raw, "do I get to offset capital gain with losses of stocks sold during this year?",
                            profile)
    assert check.ask == () and [q.key for q in check.assumed] == ["amounts", "holding_period"]
    assert ("country", "America/New_York") in check.known


def test_a_fact_the_model_claims_but_nobody_wrote_is_not_known():
    check = clarify_question.parse(_raw(known=[_known("destination", "Goa"), _known("budget", "50k", "profile")]),
                            "Plan a holiday", PROFILE)
    assert check.known == () and "destination" in [q.key for q in check.ask]


def test_what_is_known_what_doesnt_change_the_answer_and_what_about_are_never_asked():
    missing = [_m("destination", "flips", "high", "Where to?", "x"),
               _m("vibe", "no", "high", "Beach or hills?", "x"),                    # doesn't change it
               _m("health", "flips", "high", "What about health concerns?", "x"),   # "What about ...?"
               _m("days", "flips", "high", "How many days?", "x")]
    check = clarify_question.parse(_raw(known=[_known("destination", "Kerala")], missing=missing), "trip to Kerala", "")
    assert [q.key for q in check.ask] == ["days"] and check.assumed == ()


@pytest.mark.parametrize(("complexity", "asked"), [("instant", 0), ("simple", 2), ("multi_step", 2), ("goal", 2)])
def test_how_many_questions_depends_on_how_big_it_is(complexity, asked):
    check = clarify_question.parse(_raw(complexity=complexity), "Plan a holiday", "")
    assert len(check.ask) == asked and len(check.ask) + len(check.assumed) == len(TRIP)


@pytest.mark.parametrize(("complexity", "most"), [("simple", 10), ("multi_step", 10), ("goal", 10)])
def test_at_most_ten_questions_whatever_the_size(complexity, most):
    """Owner, 2026-12-29: "max 10, don't limit it to simple question, plan or goal"."""
    many = [_m(f"f{i}", "flips", "high", f"Question {i}?", "x") for i in range(12)]
    check = clarify_question.parse(_raw(complexity=complexity, missing=many), "help me", "")
    assert len(check.ask) == most and len(check.ask) + len(check.assumed) == 12


def test_ten_questions_still_only_ask_what_changes_the_answer():
    many = [_m(f"f{i}", "flips", "high", f"Question {i}?", "x") for i in range(4)]
    many += [_m(f"d{i}", "detail", "high", f"Detail {i}?", "x") for i in range(6)]
    check = clarify_question.parse(_raw(complexity="goal", missing=many), "help me", "")
    assert [q.key for q in check.ask] == ["f0", "f1", "f2", "f3"]


def test_the_limit_is_ten_for_every_size():
    assert clarify_question.MAX_QUESTIONS == {"instant": 0, "simple": 10, "multi_step": 10, "goal": 10}
    assert max(clarify_question.MAX_QUESTIONS.values()) <= clarify_question.MAX_MISSING


def test_one_round_only_after_a_reply_to_wis_questions_nothing_is_asked():
    check = clarify_question.parse(_raw(known=[_known("destination", "Kerala")], answers=True), "Kerala, 4 days", PROFILE,
                            asked_topic="family trip")
    assert check.asked_before and check.ask == ()
    assert [q.key for q in check.assumed] == ["days", "people", "budget"]
    note = check.details_note()
    assert note.startswith("[details they gave: destination: Kerala | not given - assume: ")
    assert "budget: mid-range" in note
    # Shown above the answer by code (owner, 2026-12-30), so the writer doesn't repeat it.
    assert note.endswith(f"{clarify_question.SHOWN_NOTE}]")
    shown = check.shown_block()
    # "days" would have been asked and is still missing: they weren't sure of it.
    assert shown.startswith("*What I know about you:* destination: Kerala\n*You weren't sure about:* days\n*Assuming:* ")
    assert "mid-range" in shown


def test_when_wi_already_knows_them_the_answer_says_so():
    """Owner, 2026-12-29: no questions because Wi knows them ("switch my career", a backend engineer on file):
    the answer opens by saying what it knew, so they feel known. What they said themselves stays "they gave"."""
    profile = "Works as a backend engineer on AI systems. Lives in Pune, India."
    check = clarify_question.parse(
        _raw("career switch", "simple", known=[_known("current_role", "backend engineer on AI systems", "profile"),
                                               _known("goal", "switch my career")], missing=()),
        "i want to switch my career", profile)
    assert check.ask == () and check.from_profile == ("current_role",)
    note = check.details_note()
    assert "details they gave: goal: switch my career" in note
    assert "what Wi already knows about them and used: current_role: backend engineer on AI systems" in note
    assert check.shown_block().startswith(
        "*What I know about you:* current role: backend engineer on AI systems; goal: switch my career")


def test_known_from_the_profile_but_still_asking_says_nothing_about_knowing():
    profile = "Works as a backend engineer. Lives in Pune, India."
    check = clarify_question.parse(_raw(known=[_known("role", "backend engineer", "profile")]), "Plan a holiday", profile)
    assert check.ask and check.shown_block() == ""        # questions first: nothing shown yet


def test_assuming_without_asking_also_says_so_first():
    """Owner, 2026-12-29: "we have not asked clarification questions, tell me that"."""
    check = clarify_question.parse(_raw(complexity="instant"), "Plan a holiday", "")
    assert check.ask == () and check.assumed
    assert check.shown_block() == ""      # a plain fact: just the answer
    cheap = [_m("budget", "detail", "low", "What budget?", "mid-range")]
    one = clarify_question.parse(_raw(complexity="multi_step", missing=cheap), "Plan a holiday", "")
    assert one.ask == () and one.shown_block() == "*Assuming:* mid-range"


def test_not_sure_answers_show_under_you_werent_sure_about():
    """Owner, 2026-12-30: "Not sure" is asked again next time, and the answer shows it."""
    asked = clarify_question.parse(_raw(known=[_known("destination", "Kerala")]), "Plan a holiday", PROFILE)
    after = clarify_question.answered(asked)
    assert after.ask == () and after.unsure == asked.ask
    shown = after.shown_block()
    assert asked.ask and shown.startswith("*You weren't sure about:* " + "; ".join(q.key for q in asked.ask))
    assert "\n*Assuming:* " in shown


def test_a_new_message_that_doesnt_answer_is_asked_again():
    """Live 2026-12-04: questions went unanswered, 40 minutes later "want to prepare for system design" was taken
    as the answer and got a plan built only on assumptions."""
    check = clarify_question.parse(_raw("interview prep", "goal", answers=False), "want to prepare for system design", "",
                            asked_topic="interview prep")
    assert not check.asked_before and len(check.ask) == 2


@pytest.mark.parametrize(("open_items_on", "asked_before"), [(False, True), (True, False)])
def test_the_model_sees_wis_previous_questions_and_no_fixed_topic_list(monkeypatch, open_items_on, asked_before):
    """With open items on, the reply router alone decides whether this
    message answers Wi's questions (W-010); the model's own judgement only
    counts when they're off."""
    seen = {}

    class Model:
        def complete(self, system, user, *a, **k):
            seen["system"], seen["prompt"] = system, user
            return _raw("interview prep", "goal", answers=True)

    monkeypatch.setattr(clarify_question, "fast_client", lambda usage: Model())
    monkeypatch.setattr(get_settings().agent, "open_items_enabled", open_items_on)
    asked = ToolMessage("q", tool_call_id="t", name="get_answer",
                        artifact={"kind": "clarify", "text": "1. When is the interview?", "topic": "interview prep"})
    messages = [HumanMessage("plan for system design"), asked, AIMessage("q"), HumanMessage("in 3 weeks")]
    import asyncio
    check = asyncio.run(clarify_question.check("system design plan", "", {"messages": messages}, user_id=USER))
    assert "Questions Wi asked recently: 1. When is the interview?" in seen["prompt"]
    assert check.asked_before is asked_before
    assert "cost_if_wrong" in seen["system"] and "never ask" in seen["system"] and "Topics" not in seen["system"]


async def test_context_has_up_to_ten_complete_turns_without_topic_rules(monkeypatch):
    seen = {}

    class Model:
        def complete(self, system, user, *args, **kwargs):
            seen["prompt"] = user
            return _raw("college major", "multi_step", canonical="Should the user's daughter choose economics?",
                        relation="follow_up", intent="decision_support")

    monkeypatch.setattr(clarify_question, "fast_client", lambda usage: Model())
    messages = [
        HumanMessage("Should my daughter major in economics?"), AIMessage("We can assess fit and career paths."),
        HumanMessage("What should I make for dinner?"), AIMessage("Try a vegetable curry."),
        HumanMessage("Will it rain tomorrow?"), AIMessage("I can check the forecast."),
        HumanMessage("Remind me to call Sam."), AIMessage("What time should I remind you?"),
        HumanMessage("What are the career prospects?"),
    ]
    state = {"messages": messages, "profile": PROFILE, "about_user": f"{PROFILE}\nWork: Product manager"}
    check = await clarify_question.check("economics career prospects", "", state, user_id=USER)

    prompt = seen["prompt"]
    assert "Current user's exact words:\nWhat are the career prospects?" in prompt
    assert "User: Remind me to call Sam.\nWi: What time should I remind you?" in prompt
    assert "User: Should my daughter major in economics?\nWi: We can assess fit and career paths." in prompt
    assert prompt.count(PROFILE) == 1
    assert check.canonical_question == "Should the user's daughter choose economics?"
    assert check.relation == "follow_up" and check.intent == "decision_support"


def test_history_is_limited_to_the_previous_ten_complete_turns():
    messages = [message for i in range(12) for message in (HumanMessage(f"User {i}"), AIMessage(f"Wi {i}"))]
    history = clarify_question._prior_dialogue([*messages, HumanMessage("Current")])
    assert [exchange.text for exchange in history if exchange.role == "user"] == [f"User {i}" for i in range(2, 12)]


def test_a_possible_emergency_is_answered_first_and_asked_after():
    raw = _raw("pet swallowed something", "simple", urgent=True, known=[_known("pet", "My dog")], missing=PET)
    check = clarify_question.parse(raw, "My dog grabbed a handful of grapes from the counter", "")
    assert check.urgent and check.ask == ()
    assert [q.key for q in check.follow_ups] == ["what_since", "other_signs"]
    assert check.details_note().startswith("[possible emergency | details they gave: pet: My dog")
    assert check.follow_up_text().startswith("To help further: What's happening")


def test_the_log_has_a_generic_label_and_counts_never_words():
    record = clarify_question.parse(_raw(known=[_known("destination", "Kerala")]), "Kerala trip", "").record()
    assert record == {"kind": "family trip", "complexity": "multi_step", "urgent": False,
                      "relation": "new", "intent": "other", "asked": 1, "assumed": 2,
                      "known": 1, "asked_before": False, "second_reading": "not_run",
                      "asked_from_second_reading": 0, "priorities": [6, 2, 2]}


def test_a_single_question_is_not_numbered():
    check = clarify_question.parse(_raw("choosing a school", "simple",
                                 missing=[_m("age", "flips", "high", "Your child's age?", "primary school",
                                             ("Under 5", "5-10", "Older"))]),
                            "which school?", "")
    assert check.questions_message().splitlines()[1] == "Your child's age? (Under 5 / 5-10 / Older)"


def test_previous_questions_look_back_a_few_turns():
    """Answers after one other message in between still count; after LOOK_BACK_TURNS they don't."""
    asked = ToolMessage("q", tool_call_id="t", name="get_answer", artifact={"kind": "clarify", "topic": "trip"})
    start = [HumanMessage("plan a trip"), asked, AIMessage("q")]
    assert clarify_question.previous_clarify_topic([*start, HumanMessage("Kerala")]) == "trip"
    one_between = [*start, HumanMessage("what's 2+2"), AIMessage("4"), HumanMessage("Kerala")]
    assert clarify_question.previous_clarify_topic(one_between) == "trip"
    many = [*start] + [m for i in range(clarify_question.LOOK_BACK_TURNS) for m in (HumanMessage(f"m{i}"), AIMessage("x"))]
    assert clarify_question.previous_clarify_topic([*many, HumanMessage("Kerala")]) is None
    assert clarify_question.previous_clarify_topic([HumanMessage("hi")]) is None


def test_questions_from_hours_ago_are_not_answered_by_a_new_message():
    """2026-12-09: questions from an earlier day made "I have an itchy scalp"
    count as their answer, so Wi asked nothing."""
    from datetime import UTC, datetime, timedelta

    from wi_super_root.agent.memory.chat.messages import stamped_id

    def turn(text, at):
        return HumanMessage(text, id=stamped_id(at))

    asked = ToolMessage("q", tool_call_id="t", name="get_answer", artifact={"kind": "clarify", "topic": "trip"})
    now = datetime(2026, 12, 9, 16, 19, tzinfo=UTC)
    recent = [turn("plan a trip", now - timedelta(minutes=20)), asked, AIMessage("q")]
    assert clarify_question.previous_clarify_topic([*recent, turn("Kerala", now)]) == "trip"
    old = [turn("plan a trip", now - clarify_question.ASKED_WITHIN - timedelta(minutes=1)), asked, AIMessage("q")]
    assert clarify_question.previous_clarify_topic([*old, turn("I have an itchy scalp", now)]) is None


def test_the_prompt_lists_a_symptoms_missing_facts():
    prompt = clarify_question._PROMPT
    assert "how long it has lasted, how bad it is and what else comes with it" in prompt
    assert 'Such a question is never "instant"' in prompt


async def test_a_failed_model_call_means_no_questions(monkeypatch):
    class Broken:
        def complete(self, *a, **k):
            raise RuntimeError("down")
    monkeypatch.setattr(clarify_question, "fast_client", lambda usage: Broken())
    assert await clarify_question.check("plan a trip", "", {"messages": []}, user_id=USER) is None


@pytest.mark.parametrize(("mode", "demo", "on"), [
    ("off", True, False), ("all", False, True), ("demo", True, True), ("demo", False, False),
])
def test_enabled_for(monkeypatch, mode, demo, on):
    monkeypatch.setattr(get_settings().agent, "clarify_in_answer", mode)
    flags = clarify_question.get_data_access_settings().feature_flags
    monkeypatch.setattr(type(flags), "is_demo_phone", lambda self, number: demo)
    assert clarify_question.enabled_for("910000000000") is on


def test_it_is_on_by_default():
    assert get_settings().agent.__class__().clarify_in_answer == "all"


def test_quotes_match_whatever_the_case_spacing_or_punctuation():
    assert clarify_question.quoted_in("  KERALA, ", "trip to   kerala in Jan")
    assert not clarify_question.quoted_in("Goa", "trip to Kerala") and not clarify_question.quoted_in("a", "a trip")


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
    monkeypatch.setattr(answer_research, "research", research)
    monkeypatch.setattr(answer_web_search, "quick_answer", quick)
    monkeypatch.setattr(clarify_question, "check", check)
    monkeypatch.setattr(clarify_question, "enabled_for", lambda number: True)
    monkeypatch.setattr(get_settings().agent, "research_threshold", 0.85)
    monkeypatch.setattr(answer_plan, "weekly_check_in", check_in)
    return seen


async def _get_answer(question="Plan a holiday for my family", details="", make_plan=False):
    return await tool_module.get_answer.coroutine(question=question, details=details, config=CONFIG, state=STATE,
                                                  make_plan=make_plan)


async def test_missing_details_are_asked_once_and_sent_as_they_are(world):
    world["check"] = clarify_question.parse(_raw(), "Plan a holiday for my family", PROFILE)
    text, artifact = await _get_answer()
    assert artifact == {"kind": clarify_question.CLARIFY_ARTIFACT_KIND, "text": text, "topic": "family trip",
                        "buttons": [{"id": "oi:0123abcd:s", "title": "Just suggest"}],   # carries its item id
                        "question": "Plan a holiday for my family"}                      # what the answers will answer
    assert text.startswith("To get this right for you") and world["research"] == []
    assert world["scored"] == []                          # no score before the questions: clarification comes first


async def test_the_waiting_item_keeps_the_question_its_answers_will_answer(world, monkeypatch):
    saved = []

    async def open_item(user_id, kind, payload):
        saved.append(payload)
        return "0123abcd"

    monkeypatch.setattr(open_items, "open_item", open_item)
    monkeypatch.setattr(get_settings().agent, "open_items_enabled", True)
    world["check"] = clarify_question.parse(_raw(), "Plan a holiday for my family", PROFILE)
    await _get_answer()
    assert saved[0]["original"] == "Plan a holiday for my family"


async def test_after_the_answers_research_gets_what_to_assume(world):
    world["check"] = clarify_question.parse(_raw(known=[_known("destination", "Kerala")], answers=True), "Kerala", PROFILE,
                                     "family trip")
    text, artifact = await _get_answer("Plan a family holiday to Kerala")
    assert artifact == {"kind": answers_run.RESEARCH_ARTIFACT_KIND, "text": text,
                        "question": "Plan a family holiday to Kerala"}   # no plan offer
    assert world["scored"] == ["Plan a family holiday to Kerala"]   # scored once, on the complete question
    details = world["research"][0][1]
    assert details.startswith("[details they gave: destination: Kerala | not given - assume: ")
    assert text.startswith("*What I know about you:* destination: Kerala")


async def test_an_emergency_gets_research_then_the_follow_up_questions(world):
    raw = _raw("pet swallowed something", "simple", urgent=True, known=[_known("pet", "My dog")], missing=PET)
    world["check"] = clarify_question.parse(raw, "My dog grabbed grapes", "")
    text, _ = await _get_answer("My dog grabbed grapes")
    assert world["research"][0][1].startswith("[possible emergency")
    assert text.startswith("*Steps*") and text.endswith("Any other signs - eating, energy, vomiting?")


async def test_clarification_runs_whatever_the_score_a_low_score_still_asks(world):
    world["score"] = 0.3
    world["check"] = clarify_question.parse(_raw(), "Plan a holiday for my family", PROFILE)
    text, artifact = await _get_answer()
    assert artifact["kind"] == clarify_question.CLARIFY_ARTIFACT_KIND and world["checked"] == ["Plan a holiday for my family"]


async def test_downstream_steps_receive_the_canonical_question(world):
    world["check"] = clarify_question.parse(
        _raw("college major", "simple", missing=(), canonical="Should the user's daughter choose economics?",
             relation="follow_up", intent="decision_support"),
        "What about economics?", PROFILE,
    )
    await _get_answer("What about economics?")
    assert world["scored"] == ["Should the user's daughter choose economics?"]


async def test_clarification_answer_keeps_the_question_built_in_code(world):
    original = "What should my child major in?"
    questions = ("1. What are your child's main interests?\n"
                 "2. What subjects does your child excel in?\n"
                 "3. How important are job prospects?")
    answers = "1. arts\n2. animals and wildlife\n3. somewhat important"
    asked = ToolMessage("q", tool_call_id="t", name="get_answer", artifact={
        "kind": clarify_question.CLARIFY_ARTIFACT_KIND, "topic": "college major", "text": questions,
        "question": original,
    })
    state = {"profile": PROFILE, "messages": [HumanMessage(original), asked, AIMessage(questions), HumanMessage(answers)]}
    world["check"] = clarify_question.parse(
        _raw("college major", "multi_step", missing=(), canonical="Explore nature journaling as a hobby",
             relation="clarification_answer", intent="decision_support"),
        answers, PROFILE,
    )

    await answers_run.answer("Explore nature journaling as a hobby", "", CONFIG, state, answered=True)

    assert world["scored"] == [f"{original}\n{questions}\nTheir answers: {answers}"]


async def test_a_simple_fact_asks_nothing_and_gets_no_plan_offer(world):
    world["score"] = 0.2
    world["check"] = clarify_question.parse(_raw("travel timing", "instant"), "best time to visit Goa?", "")
    assert await _get_answer("best time to visit Goa?") == ("Goa", None)


async def test_a_low_score_goal_gets_the_quick_answer_and_no_plan_offer(world):
    """Owner, 2026-12-15: no [Make it a plan] button after an answer."""
    world["score"] = 0.3                                                # no research
    world["check"] = clarify_question.parse(_raw("interview prep", "goal", answers=True), "x", "", "interview prep")
    text, artifact = await _get_answer("prepare for system design interviews")
    # What Wi assumed is shown above the answer, so the answer is sent exactly as written.
    assert "*Assuming:* " in text and text.endswith("\n\nGoa")
    assert artifact == {"kind": answers_run.ANSWER_ARTIFACT_KIND, "text": text,
                        "question": "prepare for system design interviews"}
    assert "not given - assume: " in world["quick"][0]


async def test_a_researched_goal_gets_no_plan_offer_either(world):
    world["score"] = 0.9
    world["check"] = clarify_question.parse(_raw("interview prep", "goal", answers=True), "x", "", "interview prep")
    _, artifact = await _get_answer("prepare for system design interviews")
    assert artifact["kind"] == answers_run.RESEARCH_ARTIFACT_KIND and "follow_up" not in artifact


async def test_make_it_a_plan_researches_whatever_the_score_and_sets_a_weekly_check_in(world):
    world["score"] = 0.3
    world["check"] = clarify_question.parse(_raw("interview prep", "goal"), "make it a plan", "")      # would ask...
    text, artifact = await _get_answer("System design interview plan", make_plan=True)
    assert artifact["kind"] == answers_run.RESEARCH_ARTIFACT_KIND and "follow_up" not in artifact  # ...but doesn't
    assert world["check_ins"] == ["System design interview plan"]
    assert text.endswith("every Monday at 9:00 I'll check in on your plan.")


async def test_no_plan_offer_for_an_emergency(world):
    raw = _raw("pet swallowed something", "simple", urgent=True, missing=PET)
    world["check"] = clarify_question.parse(raw, "My dog grabbed grapes", "")
    _, artifact = await _get_answer("My dog grabbed grapes")
    assert "follow_up" not in artifact


async def test_no_check_result_answers_as_before(world):
    text, artifact = await _get_answer()
    assert artifact["kind"] == answers_run.RESEARCH_ARTIFACT_KIND
    assert world["research"][0][1] == f"about the user: {PROFILE}"          # no note added


def test_the_questions_are_sent_verbatim_not_rephrased_by_the_agent():
    questions = ToolMessage("q", tool_call_id="t", name="get_answer",
                            artifact={"kind": clarify_question.CLARIFY_ARTIFACT_KIND, "text": "1. Where?", "topic": "trip"})
    result = {"messages": [HumanMessage("plan a trip"), questions, AIMessage("Sure! Where would you like to go?")]}
    assert graph_module.reply_from_result(result).text == "1. Where?"


# --- one set of questions per turn (live 2026-12-04: the agent called get_answer twice) ---

def _questions(text="1. When?", tool_call_id="t1"):
    return ToolMessage("q", tool_call_id=tool_call_id, name="get_answer",
                       artifact={"kind": clarify_question.CLARIFY_ARTIFACT_KIND, "text": text, "topic": "interview_prep"})


def test_asked_this_turn_looks_only_at_the_current_turn():
    assert clarify_question.asked_this_turn([HumanMessage("plan it"), _questions()])
    assert not clarify_question.asked_this_turn([HumanMessage("plan it"), _questions(), AIMessage("q"), HumanMessage("in 3 weeks")])
    assert not clarify_question.asked_this_turn([])


async def test_a_second_call_in_the_same_turn_asks_nothing_and_researches_nothing(world, monkeypatch):
    state = {"profile": PROFILE, "messages": [HumanMessage("can you create a plan for it"), _questions()]}
    text, artifact = await tool_module.get_answer.coroutine(question="system design plan", details="", config=CONFIG,
                                                            state=state)
    assert (text, artifact) == (answers_run.ALREADY_ASKED, None)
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

def test_a_follow_up_is_its_own_message_with_buttons():
    """Offers already sent keep working; a follow_up still goes out as its own message."""
    offer = {"text": "Want to turn this into a plan Wi tracks with you?", "buttons": [plan.MAKE_PLAN, plan.NO_PLAN]}
    answer = ToolMessage("a", tool_call_id="t", name="get_answer", artifact={
        "kind": answers_run.ANSWER_ARTIFACT_KIND, "text": "Here's how to prepare...", "follow_up": offer})
    reply = graph_module.reply_from_result({"messages": [HumanMessage("prepare for system design"), answer]})
    assert [m.text for m in reply.messages] == ["Here's how to prepare...", offer["text"]]
    assert [b["title"] for b in reply.messages[1].buttons] == ["Make it a plan", "No thanks"]


def test_button_titles_fit_whatsapp():
    for button in (plan.JUST_SUGGEST, plan.MAKE_PLAN, plan.NO_PLAN):
        assert len(button["title"]) <= 20 and len(button["id"]) <= 256
    assert set(plan.TAP_MESSAGES) == {plan.JUST_SUGGEST["id"], plan.MAKE_PLAN["id"], plan.NO_PLAN["id"]}


def test_the_settings_never_print_api_keys():
    shown = repr(get_settings().agent)
    assert "openai_api_key" not in shown and "exa_api_key" not in shown and "anthropic_api_key" not in shown


@pytest.mark.parametrize(("changes", "cost", "asked"), [
    ("flips", "high", True), ("flips", "medium", True), ("flips", "low", False),
    ("detail", "high", False), ("detail", "low", False),
])
def test_asked_only_when_the_answer_flips_and_a_wrong_guess_costs_at_least_medium(changes, cost, asked):
    check = clarify_question.parse(_raw(complexity="simple", missing=[_m("x", changes, cost, "Which one?", "the usual")]),
                            "help", "")
    assert bool(check.ask) is asked and (bool(check.assumed) is not asked)


def test_the_highest_priority_is_asked_first_whatever_the_models_order():
    missing = [_m("budget", "detail", "high", "Budget?", "mid"), _m("dates", "flips", "medium", "When?", "soon"),
               _m("where", "flips", "high", "Where?", "near")]
    check = clarify_question.parse(_raw(complexity="simple", missing=missing), "plan a trip", "")
    assert [q.key for q in check.ask] == ["where", "dates"] and [q.key for q in check.assumed] == ["budget"]


def test_options_are_short_and_at_most_three():
    item = _m("where", "flips", "high", "Where?", "near", ("Beach", "Hills", "Abroad", "Desert", "x" * 40))
    (q,) = clarify_question.parse(_raw(complexity="simple", missing=[item]), "trip", "").ask
    assert q.options == ("Beach", "Hills", "Abroad")


# --- the second reading, high-stakes questions only --------------------------------------------

TAX = [_m("income", "detail", "medium", "Roughly what's your income?", "a salaried income")]
WHOSE = {"fact": "whose_return", "cost_if_wrong": "high", "ask": "Is this for your own return or your father's?",
         "options": ["Mine", "My father's"], "assume": "their own return"}
YEAR = {"fact": "tax_year", "cost_if_wrong": "medium", "ask": "Which year - this one or last?",
        "options": ["This year", "Last year"], "assume": "this year"}


def _second(readings=("their own return", "their father's return"), differ=(WHOSE,)):
    return json.dumps({"readings": list(readings), "differ_on": list(differ)})


def _tax(**k):
    return clarify_question.parse(_raw("tax filing", "simple", missing=TAX, stakes=True, **k), "can I claim the HRA?", "")


def test_only_high_stakes_questions_get_a_second_reading():
    assert clarify_question.high_stakes(_tax())                                         # the reading says so
    assert not clarify_question.high_stakes(clarify_question.parse(_raw(), "plan a holiday", ""))
    assert clarify_question.high_stakes(clarify_question.parse(_raw("interview prep", "goal"), "prep me", ""))
    costly = [_m("age", "detail", "high", "Child's age?", "school age")]
    assert clarify_question.high_stakes(clarify_question.parse(_raw("dose", "simple", missing=costly), "dose?", ""))
    pet = clarify_question.parse(_raw("pet", "simple", urgent=True, missing=PET, stakes=True), "grapes", "")
    assert not clarify_question.high_stakes(pet)                                        # an emergency is never held up
    assert not clarify_question.high_stakes(clarify_question.parse(_raw("fact", "instant", stakes=True), "x", ""))
    answered = clarify_question.parse(_raw(stakes=True, answers=True), "Kerala", "", "family trip")
    assert not clarify_question.high_stakes(answered)                                   # never a second round


def test_facts_the_readings_disagree_on_join_the_list_and_the_same_rules_decide():
    check = clarify_question.widened(_tax(), _second(differ=(WHOSE, YEAR)))
    assert check.second_reading == "added" and check.added == ("whose_return", "tax_year")
    assert [q.key for q in check.ask] == ["whose_return", "tax_year"]     # flips x high = 9 first
    assert {q.key for q in check.assumed} == {"income"}                    # the rest assumed, stated
    record = check.record()
    assert record["second_reading"] == "added" and record["asked_from_second_reading"] == 2


def test_one_reading_adds_nothing_and_known_or_noted_facts_are_never_added_again():
    assert clarify_question.widened(_tax(), _second(readings=("their own return",))).second_reading == "nothing"
    again = {**WHOSE, "fact": "income"}
    same_ask = {**WHOSE, "fact": "salary", "ask": "Roughly what's your income?"}
    check = clarify_question.widened(_tax(), _second(differ=(again, same_ask)))
    assert check.second_reading == "nothing" and [q.key for q in check.assumed] == ["income"]
    known = clarify_question.parse(_raw("tax filing", "simple", missing=TAX, stakes=True,
                                        known=[_known("whose_return", "my father")]), "my father's HRA claim", "")
    assert clarify_question.widened(known, _second()).added == ()


def test_at_most_two_facts_are_added():
    many = [{**YEAR, "fact": f"f{i}", "ask": f"Question {i}?"} for i in range(4)]
    assert len(clarify_question.widened(_tax(), _second(differ=many)).added) == clarify_question.MAX_ADDED


class _TwoReadings:
    """The first call reads the question; the second lists the readings."""

    def __init__(self, first, second):
        self.first, self.second, self.calls = first, second, []

    def complete(self, system, user, *a, **k):
        self.calls.append(user)
        if "readings" in system:
            if isinstance(self.second, Exception):
                raise self.second
            return self.second
        return self.first


async def test_check_asks_what_the_second_reading_found(monkeypatch):
    monkeypatch.setattr(get_settings().agent, "clarify_second_reading", True)
    model = _TwoReadings(_raw("tax filing", "simple", missing=TAX, stakes=True), _second())
    monkeypatch.setattr(clarify_question, "fast_client", lambda usage: model)
    check = await clarify_question.check("can I claim HRA", "", {"messages": [HumanMessage("can I claim HRA")]},
                                         user_id=USER)
    assert [q.key for q in check.ask] == ["whose_return"] and len(model.calls) == 2
    assert model.calls[1].endswith("Facts Wi already noted as missing: income")


async def test_a_failed_second_reading_keeps_the_first(monkeypatch):
    monkeypatch.setattr(get_settings().agent, "clarify_second_reading", True)
    model = _TwoReadings(_raw("tax filing", "simple", missing=TAX, stakes=True), RuntimeError("down"))
    monkeypatch.setattr(clarify_question, "fast_client", lambda usage: model)
    check = await clarify_question.check("can I claim HRA", "", {"messages": []}, user_id=USER)
    assert check.second_reading == "failed" and check.ask == () and [q.key for q in check.assumed] == ["income"]


async def test_no_second_call_when_it_is_off_or_the_stakes_are_low(monkeypatch):
    model = _TwoReadings(_raw("tax filing", "simple", missing=TAX, stakes=True), _second())
    monkeypatch.setattr(clarify_question, "fast_client", lambda usage: model)
    await clarify_question.check("can I claim HRA", "", {"messages": []}, user_id=USER)      # off (conftest)
    monkeypatch.setattr(get_settings().agent, "clarify_second_reading", True)
    model.first = _raw()                                                                    # a holiday: low stakes
    await clarify_question.check("plan a holiday", "", {"messages": []}, user_id=USER)
    assert len(model.calls) == 2                                                            # one each, no second reading


ACNE_QUESTIONS = ("To get this right for you, a few quick questions:\n1. How long have you been experiencing recurring "
                  "acne? (weeks / months / years)\n2. How severe is your acne? (mild / moderate / severe)\n3. What "
                  "treatments have you tried so far? (over-the-counter / prescription / natural remedies)")


def test_the_answers_to_wis_questions_keep_the_question_they_answer():
    """Live 2026-12-20: after "My acne keeps coming back..." and its three questions, the
    agent passed only the answers, and Wi answered about headaches."""
    asked = ToolMessage("q", tool_call_id="t", name="get_answer", artifact={
        "kind": "clarify", "topic": "recurring acne treatment", "text": ACNE_QUESTIONS,
        "question": "My acne keeps coming back no matter what I use"})
    messages = [HumanMessage("My acne keeps coming back no matter what I use"), asked, AIMessage("q"),
                HumanMessage("1. weeks\n2. moderate\n3. natural remedies")]
    original, questions = clarify_question.previous_request(messages)
    assert original == "My acne keeps coming back no matter what I use" and questions == ACNE_QUESTIONS
    full = clarify_question.complete_question(original, questions, "1. weeks\n2. moderate\n3. natural remedies",
                                              "weeks, moderate, natural remedies")
    assert full.startswith("My acne keeps coming back") and "How severe is your acne?" in full
    assert full.endswith("Their answers: 1. weeks\n2. moderate\n3. natural remedies")
    # The agent already passed the whole question: kept as it is.
    given = "My acne keeps coming back no matter what I use - weeks, moderate, natural remedies"
    assert clarify_question.complete_question(original, questions, "x", given) == given


def test_older_questions_without_the_kept_question_fall_back_to_the_users_message():
    asked = ToolMessage("q", tool_call_id="t", name="get_answer",
                        artifact={"kind": "clarify", "topic": "trip", "text": "1. Where to?"})
    messages = [HumanMessage("plan a trip for my family"), asked, AIMessage("q"), HumanMessage("Kerala")]
    assert clarify_question.previous_request(messages) == ("plan a trip for my family", "1. Where to?")
    assert clarify_question.previous_request([HumanMessage("hi")]) is None


def test_options_are_kept_whole_not_cut_at_twenty():
    """Owner, 2026-12-29: "options are truncated" - "Mentorship opportunities" showed as
    "Mentorship opportuni" (cut at WhatsApp's 20-character button limit)."""
    item = _m("kind", "flips", "high", "What type of advice?", "general",
              ("General advice", "Specific resources", "Mentorship opportunities"))
    (q,) = clarify_question.parse(_raw(complexity="simple", missing=[item]), "career change", "").ask
    assert q.options == ("General advice", "Specific resources", "Mentorship opportunities")
    assert q.text.endswith("(General advice / Specific resources / Mentorship opportunities)")


def test_a_very_long_option_is_cut_at_a_word_and_never_breaks_the_list():
    assert clarify_question._option_text("Yes (twice) / maybe") == "Yes twice, maybe"
    cut = clarify_question._option_text("A remote role at a large company with good mentoring")
    assert len(cut) <= clarify_question.OPTION_CHARS and not cut.endswith(" ") and "mentoring" not in cut


def test_options_are_asked_for_short_and_buttons_drop_whole_words():
    """Owner, 2026-12-29: "can we reduce the text instead of cut": the model words options in at most
    20 characters; a longer one on a WhatsApp button loses whole words, never half of one."""
    from wi_super_root.agent.waiting import open_items

    assert clarify_question._PROMPT.count("at most 20 characters") >= 1
    assert open_items._title("Mentorship opportunities") == "Mentorship"
    assert open_items._title("Specific resources") == "Specific resources"
    assert open_items._title("Online courses and bootcamps") == "Online courses"
    assert open_items._title("Supercalifragilisticexpialidocious") == "Supercalifragilistic"
    (button,) = open_items.option_buttons("ab12cd34", ["Mentorship opportunities"])
    assert button["title"] == "Mentorship" and "…" not in button["title"]
