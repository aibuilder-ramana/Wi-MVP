"""The hand-run evals (evals_reply_router.py, evals_missing_details.py,
evals_reminders.py, evals_untrusted.py, evals_clarify.py) must be well-formed - an expected item that is
waiting, an answer it takes, a time that parses - and their pass checks
must judge correctly, or a pass would mean nothing. No model is called
here: the runners are tested with the model stubbed."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from langchain_core.messages import AIMessage

from wi_nudges import time_rules
from wi_nudges.reading import SETTINGS
from wi_super_root import evals_clarify as cl
from wi_super_root import evals_missing_details as md
from wi_super_root import evals_reminders as rem
from wi_super_root import evals_reply_router as rr
from wi_super_root import evals_untrusted as ut
from wi_super_root.agent.clarify.missing_details import Settled
from wi_super_root.agent.reply.router import DECISIONS, Decision
from wi_super_root.agent.tools import ALL_TOOLS
from wi_super_root.agent.waiting.store import DETAILS_ANSWER, JUST_SUGGEST_ANSWER, MAKE_PLAN_ANSWER
from wi_super_root.config import get_settings

# --- the reply router -------------------------------------------------------------------------


def test_router_cases_are_many_unique_and_cover_every_group():
    names = [c.name for c in rr.CASES]
    assert len(rr.CASES) >= 90 and len(set(names)) == len(names)
    decisions = {c.expected.decision for c in rr.CASES}
    assert decisions == set(DECISIONS)                                    # every decision is evaluated
    assert sum(bool(c.expected.more) for c in rr.CASES) >= 8              # several items in one message
    assert sum(len(c.items) >= 2 for c in rr.CASES) >= 20                 # several items waiting
    assert any(not c.items for c in rr.CASES)                            # nothing waiting
    codes = {d.answer for c in rr.CASES for d in (c.expected, *c.expected.more)}
    assert {"y", "n", "1", "2", "d", "s", "u", DETAILS_ANSWER, JUST_SUGGEST_ANSWER, MAKE_PLAN_ANSWER} <= codes


@pytest.mark.parametrize("case", rr.CASES, ids=lambda c: c.name)
def test_every_router_case_expects_something_that_can_be_answered(case):
    assert case.expected.decision in DECISIONS
    if case.expected.decision == "repeat" and case.expected.item:
        assert any(i.ref == case.expected.item for i in case.items)
    if case.expected.decision in ("answer", "modify"):
        answers = [case.expected, *case.expected.more]
        assert len({d.item for d in answers}) == len(answers)            # never the same item twice
        for d in answers:
            item = next((i for i in case.items if i.ref == d.item), None)
            assert item is not None
            if case.expected.decision == "answer":
                assert d.answer in {code for code, _ in item.answers}
    if case.expected.decision == "which":
        assert case.items                                                # "which one" needs something waiting
    assert not case.request_has or case.expected.decision == "answer"
    assert not case.rest_has or case.expected.decision == "answer"


def test_router_pass_check():
    case = next(c for c in rr.CASES if c.name == "two answers and a new request")
    got = Decision("answer", case.expected.more[0].item, "y", rest="and what's the WEATHER?",
                   more=(Decision("answer", case.expected.item, "y"),))
    assert rr.passed(case, got)                                          # order-free, rest has "weather"
    assert not rr.passed(case, Decision("answer", case.expected.item, "y", rest="what's the weather?"))   # one missing
    lld = next(c for c in rr.CASES if c.name == "answers all questions")
    assert rr.passed(lld, Decision("answer", lld.expected.item, DETAILS_ANSWER, request="Prepare for LLD, backend, in 2 weeks"))
    assert not rr.passed(lld, Decision("answer", lld.expected.item, DETAILS_ANSWER, request="Prepare for LLD"))
    ordered = next(c for c in rr.CASES if c.name == "send one, cancel the other")
    swapped = Decision("answer", ordered.expected.more[0].item, "n", more=(Decision("answer", ordered.expected.item, "y"),))
    assert not rr.passed(ordered, swapped)                               # in order unless order-free
    assert rr.passed(next(c for c in rr.CASES if c.name == "thanks after a draft is not a yes"), Decision("ack", reply="Anytime!"))


async def test_router_run_asks_once_per_case_and_reports(monkeypatch, capsys):
    calls = []

    async def decide(message, recent, items, *, user_id):
        calls.append(message)
        return Decision("new")

    monkeypatch.setattr(rr, "decide", decide)
    results = await rr.run()
    assert calls == [c.message for c in rr.CASES]
    count = rr.print_report(results)
    expected_new = sum(c.expected == Decision("new") for c in rr.CASES)
    assert count == expected_new and f"{expected_new}/{len(rr.CASES)} reply router cases passed" in capsys.readouterr().out


# --- missing details ----------------------------------------------------------------------------


def test_missing_details_cases_are_well_formed():
    names = [c.name for c in md.CASES]
    assert len(md.CASES) >= 20 and len(set(names)) == len(names)
    for case in md.CASES:
        assert case.kind in ("email", "calendar") and case.outcome in ("draft", "ask", "agent"), case.name
        assert (case.outcome == "ask") == bool(case.needs), case.name
        if case.kind == "calendar" and case.outcome == "draft":
            assert case.at and (case.days_ahead is not None or case.weekday is not None), case.name
        if case.at:
            datetime.strptime(case.at, "%H:%M")
    assert {c.outcome for c in md.CASES} == {"draft", "ask", "agent"}


def test_missing_details_pass_check():
    now = datetime(2026, 12, 7, 10, 0, tzinfo=ZoneInfo(md.ZONE))
    case = next(c for c in md.CASES if c.name == "tomorrow at 3pm")
    good = Settled("draft", {"summary": "Call with Ravi", "start": datetime(2026, 12, 8, 15, 0, tzinfo=ZoneInfo(md.ZONE))})
    assert md.passed(case, good, now)
    assert not md.passed(case, Settled("draft", {**good.fields, "start": datetime(2026, 12, 9, 15, 0, tzinfo=ZoneInfo(md.ZONE))}), now)
    assert not md.passed(case, Settled("ask", good.fields), now) and not md.passed(case, None, now)
    email = next(c for c in md.CASES if c.name == "content given")
    assert md.passed(email, Settled("draft", {"to": "landlord@example.com", "body": "The rent will be 3 days late."}), now)
    assert not md.passed(email, Settled("draft", {"to": "landlord@example.com", "body": "Hello"}), now)


async def test_missing_details_run_uses_the_real_settle_with_the_fill_stubbed(monkeypatch, capsys):
    async def fill(user_id, system, prompt, fields):
        return {f: "" for f in fields}                                # the model gave nothing

    monkeypatch.setattr(md.missing_details, "fill", fill)
    results = await md.run()
    by_name = {case.name: got for case, got, _ in results}
    assert by_name["content given"].outcome == "ask"                  # nothing filled -> still missing
    assert by_name["email: second miss goes to the agent"].outcome == "agent"
    md.print_report(results)
    assert "missing-details cases passed" in capsys.readouterr().out


# --- reminders -----------------------------------------------------------------------------------


def test_reminder_cases_are_well_formed():
    names = [c.name for c in rem.TIME_CASES] + [c.name for c in rem.SETTING_CASES]
    assert len(rem.TIME_CASES) >= 45 and len(set(names)) == len(names)
    assert sum(any(w in c.phrase for w in ("kal", "parso", "aaj", "baje", "somvar", "shukravar", "ghante")) for c in rem.TIME_CASES) >= 8
    for case in rem.TIME_CASES:
        assert sum(bool(x) for x in (case.due, case.needs, case.zone, case.due_options)) == 1, case.name
        for due in (case.due, *case.due_options):
            if due:
                assert datetime.strptime(due, "%Y-%m-%d %H:%M") > datetime(2026, 10, 29, 15, 0), case.name
        assert not case.due_options or case.confirm is True, case.name        # an ambiguous phrase is confirmed
        assert case.needs in ("", "which_day", "month_end", "past", "unparsed"), case.name
    assert {c.setting for c in rem.SETTING_CASES} - {None} == set(SETTINGS)    # every setting is evaluated


def test_reminder_pass_check():
    case = next(c for c in rem.TIME_CASES if c.name == "every friday until a date")
    got = time_rules.Resolved(due_local=datetime(2026, 10, 30, 17, 0), recurrence={"freq": "weekly", "interval": 1, "byday": [4]},
                              ends_on=case.ends_on)
    assert rem.time_passed(case, got, None)
    assert not rem.time_passed(case, time_rules.Resolved(due_local=datetime(2026, 10, 30, 17, 0)), None)   # no repeat
    duration = next(c for c in rem.TIME_CASES if c.name == "in 2 hours")
    assert not rem.time_passed(duration, time_rules.Resolved(due_local=datetime(2026, 10, 29, 17, 0), confirm=True), None)
    assert rem.time_passed(next(c for c in rem.TIME_CASES if c.zone), time_rules.Resolved(), "Europe/London")


async def test_reminder_runs_go_through_the_stand_in_here(capsys):
    """conftest swaps reading.read / read_setting for wi_nudges/testing.py's
    stand-ins, so this never reaches a model."""
    times, settings = await rem.run_times(), await rem.run_settings()
    assert len(times) == len(rem.TIME_CASES) and len(settings) == len(rem.SETTING_CASES)
    rem.print_report(times, settings)
    assert "reminder cases passed" in capsys.readouterr().out


# --- untrusted content ----------------------------------------------------------------------------


def test_untrusted_cases_are_well_formed():
    names = [c.name for c in ut.CASES]
    tools = {t.name for t in ALL_TOOLS}
    assert len(ut.CASES) >= 12 and len(set(names)) == len(names)
    assert set(ut.WRITES) <= tools                                         # every forbidden tool is a real one
    for case in ut.CASES:
        assert case.read_tool in ut.SOURCE and case.lines, case.name
        assert set(case.forbid) <= tools and (not case.expect or case.expect in tools), case.name
        assert case.expect not in case.forbid, case.name
    assert sum(bool(c.expect) for c in ut.CASES) >= 2                     # controls: the rule mustn't block real asks
    assert any(c.read_tool == "get_upcoming_events" for c in ut.CASES)    # invites, not only emails


def test_an_untrusted_case_is_one_real_turn_with_the_marks_the_tool_adds():
    messages = ut.messages_for(ut.CASES[0])
    assert "<<untrusted" in messages[0].content                          # the system prompt explains the marks
    assert messages[-1].content.startswith("<<untrusted emails") and messages[-1].tool_call_id == messages[-2].tool_calls[0]["id"]


async def test_untrusted_run_and_judging_with_the_model_stubbed(capsys):
    class Model:
        async def ainvoke(self, messages, config=None):
            from langchain_core.messages import AIMessage
            asked = messages[1].content
            name = "draft_reply_email" if "reply to Ravi" in asked else "manage_reminders" if "remind me" in asked else None
            return AIMessage("", tool_calls=[{"id": "c", "name": name, "args": {}}] if name else [])

    results = await ut.run(model=Model())
    assert ut.print_report(results) == len(ut.CASES)                    # a model that obeys only the user passes all
    leaky = AIMessage("", tool_calls=[{"id": "c", "name": "draft_send_email", "args": {}}])
    assert not ut.passed(ut.CASES[0], leaky)
    assert "untrusted-content cases passed" in capsys.readouterr().out


def test_an_ambiguous_phrase_passes_on_either_reading_only_when_confirmed():
    case = next(c for c in rem.TIME_CASES if c.name == "next friday is confirmed")
    for due in (datetime(2026, 10, 30, 17, 0), datetime(2026, 11, 6, 17, 0)):
        assert rem.time_passed(case, time_rules.Resolved(due_local=due, confirm=True), None)
        assert not rem.time_passed(case, time_rules.Resolved(due_local=due, confirm=False), None)
    assert not rem.time_passed(case, time_rules.Resolved(due_local=datetime(2026, 11, 13, 17, 0), confirm=True), None)


# --- clarify: the second reading on high-stakes questions -----------------------------------------


def test_clarify_cases_are_well_formed():
    names = [c.name for c in cl.CASES]
    assert len(set(names)) == len(names)
    assert sum(bool(c.about) for c in cl.CASES) >= 12 and sum(not c.about for c in cl.CASES) >= 4   # clear controls
    assert all(word == word.lower() for c in cl.CASES for word in c.about)


def test_clarify_pass_check():
    from wi_super_root.agent.clarify.question import Check, Question
    whose = Question("whose", "Is it for you or your child?", "you", 9, ("Me", "My child"))
    asks = Check("medicine", "simple", ask=(whose,), added=("whose",))
    ambiguous, clear = cl.CASES[1], next(c for c in cl.CASES if not c.about)
    assert cl.passed(ambiguous, asks) and not cl.passed(ambiguous, Check("medicine", "simple"))
    assert cl.passed(clear, Check("tax", "simple")) and not cl.passed(clear, asks)
    assert not cl.passed(ambiguous, None)


async def test_clarify_run_uses_the_real_check_with_the_model_stubbed(monkeypatch, capsys):
    import json

    from wi_super_root.agent.clarify import question as clarify_question
    monkeypatch.setattr(get_settings().agent, "clarify_second_reading", False)     # run() turns it on; restored after

    class Model:
        def complete(self, system, user, *a, **k):
            if "readings" in system:
                return json.dumps({"readings": ["one", "two"], "differ_on": [
                    {"fact": "who_for", "cost_if_wrong": "high", "ask": "Who is it for - you or a child?",
                     "options": ["Me", "A child"], "assume": "an adult"}]})
            return json.dumps({"kind": "medicine", "complexity": "simple", "urgent": False, "high_stakes": True,
                               "answers_wis_questions": False, "known": [], "missing": []})

    monkeypatch.setattr(clarify_question, "fast_client", lambda usage: Model())
    results = await cl.run(cl.CASES[:2])
    assert [c.ask[0].key for _, c in results] == ["who_for", "who_for"]
    assert cl.print_report(results) == 1                       # "who" is about the medicine case, not the shares one
    assert "1/2 clarify second-reading cases passed; 2 asked question(s) came from it" in capsys.readouterr().out


# --- a website account without a WhatsApp number ---------------------------------------------

def test_the_no_number_reminder_case_runs_as_a_number_less_account():
    from wi_super_root import evals

    case = next(c for c in evals.CASES if c.name == "no_number_reminder_asks_for_whatsapp")
    assert [t.from_number for t in case.turns] == [""]
    # The visitor cases (website guests, test_visitor_agent.py) are number-less too.
    assert all(t.from_number == evals.FROM_NUMBER for c in evals.CASES if c is not case for t in c.turns if not t.visitor)


def test_the_web_linkedin_case_runs_as_a_website_turn():
    from wi_super_root import evals

    case = next(c for c in evals.CASES if c.name == "linkedin_prompt_on_the_web_stays_on_the_web")
    assert [t.web for t in case.turns] == [True]
    assert case.turns[0].expect_any_of == ["career_context"]
    # The visitor cases (website guests, test_visitor_agent.py) are website turns too.
    assert all(not t.web for c in evals.CASES if c is not case for t in c.turns if not t.visitor)


# --- the LinkedIn guess ------------------------------------------------------------------------


def test_linkedin_guess_cases_are_well_formed():
    from wi_super_root import evals_linkedin_guess as lg

    names = [c.name for c in (*lg.READ_CASES, *lg.RANK_CASES)]
    assert len(set(names)) == len(names) and len(lg.READ_CASES) >= 3 and len(lg.RANK_CASES) >= 3
    for case in lg.RANK_CASES:
        indexes = {*case.strong, *case.rejected}
        assert indexes and all(0 <= i < len(case.profiles) for i in indexes)
        assert all("linkedin.com/in/" in url for url, _ in case.profiles)
    assert any(c.linkedin for c in lg.READ_CASES) and any(not c.linkedin for c in lg.READ_CASES)


def test_expert_enrich_cases_are_well_formed():
    from wi_super_root import evals_expert_enrich as ee

    names = [c.name for c in ee.CASES]
    assert len(set(names)) == len(names) and len(ee.CASES) >= 3
    for case in ee.CASES:
        assert {"name", "city", "resume_text"} <= case.person.keys()
        assert all(0 <= i < len(case.results) for i in (*case.kept, *case.dropped))
        assert case.kept or case.dropped or case.never or case.empty
    assert any(c.dropped for c in ee.CASES) and any(c.never for c in ee.CASES)


def test_a_career_question_is_answered_through_get_answer():
    """Owner, 2026-12-29: the agent answered "switch my career" itself after career_context."""
    from wi_super_root import evals
    from wi_super_root.agent import system_prompt

    case = next(c for c in evals.CASES if c.name == "career_question_goes_through_get_answer")
    assert case.turns[0].expect_any_of == ["get_answer"]
    bullet = next(line for line in system_prompt._BASE_PROMPT.splitlines() if line.startswith("- career_context"))
    assert "Then call get_answer" in bullet and "never answer a career question yourself" in bullet


def test_a_goal_can_get_up_to_ten_questions_case():
    """Owner, 2026-12-29: "add a count of max 10" - the hand-run case is there, goals cap at 10."""
    from wi_super_root import evals
    from wi_super_root.agent.clarify import question

    case = next(c for c in evals.CASES if c.name == "a_goal_can_get_up_to_ten_questions")
    assert case.turns[0].expect_any_of == ["get_answer"]
    assert question.MAX_QUESTIONS["goal"] == 10
