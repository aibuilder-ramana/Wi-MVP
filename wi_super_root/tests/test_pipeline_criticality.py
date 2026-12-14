"""whatsapp/turns.py with the criticality check: when it is called, what "gate"
and "shadow" do, and that it never delays or breaks the answer. In "gate"
mode the service is called only when the agent calls get_answer (faked here
by the agent calling classify_turn, check.asks), and the cards follow only a
score at or above RESEARCH_THRESHOLD. Also that
recommendations are computed after the answer is sent. Fakes as in
test_pipeline.py."""
import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from llm_gateway.telemetry import testing
from wi_super_root.agent.answers.criticality import client as criticality_client
from wi_super_root.agent.answers.criticality import gate as criticality_gate
from wi_super_root.agent.answers.criticality.client import Verdict
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.demo.result import RecommendationResult
from wi_super_root.tests.test_pipeline import _people, answer, world  # noqa: F401 - world is a fixture
from wi_super_root.whatsapp import turns as pipeline


def _said(text, minutes_ago=1):
    """A message the user sent a minute before this turn."""
    return HumanMessage(text, id=thread_messages.stamped_id(datetime.now(UTC) - timedelta(minutes=minutes_ago)))


NON_CRITICAL = Verdict("r", "ok", "non_critical", 0.1, "criticality/v1.1")
UNCERTAIN = Verdict("r", "ok", "uncertain", 0.7, "criticality/v1.1")
CRITICAL = Verdict("r", "ok", "critical", 0.95, "criticality/v1.1")
FAILED = Verdict("r", "timeout")


@pytest.fixture
def check(world, monkeypatch):  # noqa: F811 - the imported fixture
    """A demo number with both carousels available and a faked service."""
    world.flags.demo = True
    world.recs = [RecommendationResult(addendum="x", kind="circle_people", finalists=_people(2)),
                  RecommendationResult(addendum="y", kind="expert", candidates=[{"token": "t"}])]
    state = SimpleNamespace(world=world, verdict=CRITICAL, calls=[], cards=[], recorded=[], asks=True)
    real_agent = pipeline.ainvoke_agent

    async def agent(user_id, from_number, body, inbound_message_id=None):
        if state.asks:                                   # the agent calling get_answer
            await criticality_gate.classify_turn(body)
        return await real_agent(user_id, from_number, body, inbound_message_id)

    monkeypatch.setattr(pipeline, "ainvoke_agent", agent)

    async def classify(prompt, context, **_kw):
        state.calls.append((prompt, context))
        return state.verdict

    async def circle(to, data, query):
        state.cards.append(("circle", query))

    async def expert(to, data, query):
        state.cards.append(("expert", query))

    real_record = criticality_gate.record

    def record(mode, verdict, produced):
        state.recorded.append((mode, verdict, produced))
        real_record(mode, verdict, produced)

    async def ask(body="who can fix my roof?"):
        await answer(world, body=body, send_carousel_fn=circle, send_expert_carousel_fn=expert)

    monkeypatch.setattr(criticality_client, "classify", classify)
    monkeypatch.setattr(criticality_gate, "record", record)
    state.ask = ask
    return state


# The generated-expert carousel is gone (a real listed expert follows a researched answer instead).
BOTH = ["circle"]


def _sources(check):
    return [source for source, _ in check.cards]


async def test_off_never_calls_the_service(check):
    await check.ask()
    assert check.calls == [] and check.recorded == [] and _sources(check) == BOTH


@pytest.mark.parametrize("mode", ["shadow", "gate"])
async def test_a_non_demo_number_never_calls_the_service(check, mode):
    check.world.flags.demo = False
    check.world.flags.criticality_mode = mode
    await check.ask()
    assert check.calls == [] and check.cards == [] and check.world.rec_queries == []


@pytest.mark.parametrize("verdict", [NON_CRITICAL, UNCERTAIN, CRITICAL, FAILED])
async def test_shadow_never_changes_what_the_user_sees(check, verdict):
    check.world.flags.criticality_mode = "shadow"
    check.verdict = verdict
    await check.ask()
    assert check.world.sent == ["the answer"] and _sources(check) == BOTH
    assert check.recorded == [("shadow", verdict, {"circle"})]


async def test_shadow_counts_carousels_the_gate_would_have_taken_away(check):
    testing.start_metrics()
    before = testing.metric_value("wi.agent.criticality.shadow_disagreements")
    check.world.flags.criticality_mode = "shadow"
    check.verdict = NON_CRITICAL
    await check.ask()
    # One per carousel the gate would have skipped: only Circle's now (no generated-expert carousel).
    assert testing.metric_value("wi.agent.criticality.shadow_disagreements") == before + 1


async def test_gate_skips_both_pipelines_for_a_non_critical_request(check):
    testing.start_metrics()
    labels = {"mode": "gate", "band": "non_critical", "status": "ok", "action": "skipped"}
    before = testing.metric_value("wi.agent.criticality.decisions", **labels)
    check.world.flags.criticality_mode = "gate"
    check.verdict = NON_CRITICAL
    await check.ask()
    assert check.world.sent == ["the answer"] and check.world.rec_queries == [] and check.cards == []
    assert check.recorded == [("gate", NON_CRITICAL, None)]
    assert testing.metric_value("wi.agent.criticality.decisions", **labels) == before + 1


async def test_gate_runs_the_pipelines_for_a_researched_question(check):
    check.world.flags.criticality_mode = "gate"
    check.verdict = CRITICAL
    await check.ask()
    assert check.world.rec_queries == ["who can fix my roof?"] and _sources(check) == BOTH


@pytest.mark.parametrize("verdict", [
    UNCERTAIN, FAILED, Verdict("r", "unconfigured"), Verdict("r", "unavailable"), Verdict("r", "breaker_open"),
])
async def test_gate_skips_the_pipelines_below_the_threshold_or_without_a_score(check, verdict):
    check.world.flags.criticality_mode = "gate"
    check.verdict = verdict
    await check.ask()
    assert check.world.sent == ["the answer"] and check.world.rec_queries == [] and check.cards == []
    assert check.recorded == [("gate", verdict, None)]


async def test_a_classification_that_raises_changes_nothing(check, monkeypatch):
    async def broken(prompt, context, **_kw):
        raise RuntimeError("bug")

    monkeypatch.setattr(criticality_client, "classify", broken)
    check.world.flags.criticality_mode = "gate"
    await check.ask()
    assert check.world.events[0].status == "SUCCESS" and check.cards == []


async def test_gate_mode_sends_the_users_recent_messages_with_the_question(check):
    """agent/memory/chat/window.py: the last 2 from the last 30 minutes; an older
    or unstamped one is about something else."""
    check.world.flags.criticality_mode = "gate"
    old = HumanMessage("my dad is in the ICU", id=thread_messages.stamped_id(datetime.now(UTC) - timedelta(hours=2)))
    check.world.checkpoint = [old, HumanMessage("unstamped"), _said("my roof is old"), AIMessage("noted")]
    await check.ask()
    assert check.calls == [("who can fix my roof?", ["my roof is old"])]


async def test_the_shadow_context_is_the_earlier_messages(check):
    check.world.flags.criticality_mode = "shadow"
    check.world.checkpoint = [_said("my roof is old"), AIMessage("noted")]
    await check.ask()
    assert check.calls == [("who can fix my roof?", ["my roof is old"])]


async def test_this_turns_own_message_is_not_its_context_even_if_the_agent_wrote_it_first(check, monkeypatch):
    check.world.flags.criticality_mode = "shadow"
    earlier = thread_messages.stamped_id(datetime.now(UTC) - timedelta(minutes=5))
    check.world.checkpoint = [HumanMessage("my roof is old", id=earlier)]
    read = asyncio.Event()
    real_history, real_agent = pipeline._history_before_turn, pipeline.ainvoke_agent

    async def history(user_id, started):
        found = await real_history(user_id, started)
        read.set()
        return found

    async def agent(user_id, from_number, body, inbound_message_id=None):
        check.world.checkpoint = [*check.world.checkpoint, thread_messages.user_message(body)]   # added now, during the turn
        await asyncio.wait_for(read.wait(), 1)             # the read sees the new message
        return await real_agent(user_id, from_number, body, inbound_message_id)

    monkeypatch.setattr(pipeline, "_history_before_turn", history)
    monkeypatch.setattr(pipeline, "ainvoke_agent", agent)
    await check.ask()
    assert check.calls == [("who can fix my roof?", ["my roof is old"])]


def _slow_history(monkeypatch):
    """The pre-turn read waits until the returned event is set."""
    release = asyncio.Event()
    real = pipeline._history_before_turn

    async def slow(user_id, started):
        await release.wait()
        return await real(user_id, started)

    monkeypatch.setattr(pipeline, "_history_before_turn", slow)
    return release


@pytest.mark.parametrize("mode", ["shadow"])
async def test_a_slow_thread_read_delays_neither_the_agent_nor_the_answer(check, monkeypatch, mode):
    check.world.flags.criticality_mode = mode
    check.world.checkpoint = [_said("my roof is old")]
    release = _slow_history(monkeypatch)
    turn = asyncio.create_task(check.ask())
    await asyncio.wait({turn}, timeout=0.2)
    assert check.world.agent_calls and check.world.sent == ["the answer"] and check.calls == []
    release.set()
    await asyncio.wait_for(turn, 1)
    assert check.calls == [("who can fix my roof?", ["my roof is old"])] and _sources(check) == BOTH


@pytest.mark.parametrize("failure", ["raises", "hangs"])
async def test_an_unreadable_thread_only_costs_the_context(check, monkeypatch, failure):
    class Graph:
        async def aget_state(self, config):
            if failure == "raises":
                raise RuntimeError("db down")
            await asyncio.Event().wait()

    monkeypatch.setattr(pipeline, "get_agent_graph", lambda: Graph())
    monkeypatch.setattr(pipeline, "_HISTORY_READ_TIMEOUT_SECONDS", 0.05)
    assert await asyncio.wait_for(pipeline._history_before_turn(check.world.user.id, datetime.now(UTC)), 1) == []


async def test_gate_mode_scores_only_when_get_answer_asks_and_waits_for_the_score(check, monkeypatch):
    """Owner's design (2026-11-29): the service is called only by get_answer,
    once, on the complete question. Nothing is sent when the message arrives."""
    check.world.flags.criticality_mode = "gate"
    calls, release = [], asyncio.Event()
    real_agent = pipeline.ainvoke_agent

    async def pending(prompt, context, **_kw):
        calls.append(prompt)
        await release.wait()
        return CRITICAL

    async def agent(user_id, from_number, body, inbound_message_id=None):
        assert calls == []                                      # not called on arrival
        verdict = await criticality_gate.classify_turn(body)   # what get_answer does
        assert verdict == CRITICAL and calls == [body]
        return await real_agent(user_id, from_number, body, inbound_message_id)

    monkeypatch.setattr(criticality_client, "classify", pending)
    monkeypatch.setattr(pipeline, "ainvoke_agent", agent)
    turn = asyncio.create_task(check.ask())
    done, _ = await asyncio.wait({turn}, timeout=0.2)
    assert not done and check.world.sent == []                 # the agent is waiting for the score
    release.set()
    await asyncio.wait_for(turn, 1)
    assert check.world.sent[0] == "the answer" and len(calls) == 1      # one call per turn
    assert _sources(check) == BOTH


async def test_without_get_answer_nothing_is_scored_and_no_cards_follow(check):
    """A reminder, an email, a greeting: the agent never calls get_answer, so
    the service is never called - not even for the demo cards."""
    check.world.flags.criticality_mode = "gate"
    check.asks = False
    await check.ask(body="remind me at 5 to call mom")
    assert check.calls == [] and check.cards == [] and check.recorded == [("gate", None, None)]


@pytest.mark.parametrize("mode", ["shadow"])
async def test_the_call_runs_alongside_the_agent_and_the_answer_does_not_wait_for_it(check, monkeypatch, mode):
    check.world.flags.criticality_mode = mode
    started, release = asyncio.Event(), asyncio.Event()
    real_agent = pipeline.ainvoke_agent

    async def pending(prompt, context, **_kw):
        started.set()
        await release.wait()
        return CRITICAL

    async def agent(*args, **kwargs):
        await asyncio.wait_for(started.wait(), 1)      # already running while the agent works
        return await real_agent(*args, **kwargs)

    monkeypatch.setattr(criticality_client, "classify", pending)
    monkeypatch.setattr(pipeline, "ainvoke_agent", agent)
    turn = asyncio.create_task(check.ask())
    done, _ = await asyncio.wait({turn}, timeout=0.2)
    assert not done and check.world.sent == ["the answer"]      # sent while still pending
    # shadow does not hold the carousels back for the verdict; gate must
    assert _sources(check) == (BOTH if mode == "shadow" else [])
    release.set()
    await asyncio.wait_for(turn, 1)
    assert _sources(check) == BOTH


async def test_a_failed_agent_run_cancels_the_call(check, monkeypatch):
    check.world.flags.criticality_mode = "gate"
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def pending(prompt, context, **_kw):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def failing(user_id, from_number, body, inbound_message_id=None):
        asyncio.ensure_future(criticality_gate.classify_turn(body))      # get_answer's call, in flight
        await asyncio.wait_for(started.wait(), 1)
        raise RuntimeError("model exploded")
    monkeypatch.setattr(criticality_client, "classify", pending)
    monkeypatch.setattr(pipeline, "ainvoke_agent", failing)
    await check.ask()
    await asyncio.wait_for(cancelled.wait(), 1)
    assert check.world.sent == [pipeline.SOMETHING_WENT_WRONG] and check.world.rec_queries == []


def _linkedin_turn():
    return [
        _said("I was laid off last week"), AIMessage("sorry"),
        _said("what roles suit me?"), AIMessage("send me your LinkedIn"),
        _said("linkedin.com/in/asha"),
        ToolMessage("Saved", name="connect_linkedin", tool_call_id="1"), AIMessage("Saved"),
    ]


async def test_a_linkedin_replay_classifies_the_replayed_question_and_never_the_link(check):
    check.world.flags.criticality_mode = "gate"
    # The fake checkpoint is the same before and after the turn.
    check.world.checkpoint = _linkedin_turn()
    await check.ask(body="linkedin.com/in/asha")
    assert check.calls == [("what roles suit me?", ["I was laid off last week"])]
    assert check.cards == [("circle", "what roles suit me?")]


async def test_a_replay_before_the_thread_is_read_still_gets_its_context(check, monkeypatch):
    check.world.flags.criticality_mode = "gate"
    check.world.checkpoint = _linkedin_turn()
    release = _slow_history(monkeypatch)
    turn = asyncio.create_task(check.ask(body="here is my profile"))
    await asyncio.wait({turn}, timeout=0.2)                # replayed while the read is pending
    release.set()
    await asyncio.wait_for(turn, 1)
    # get_answer scored the message itself first; the replay replaces that.
    assert check.calls[-1] == ("what roles suit me?", ["I was laid off last week"]) and _sources(check) == BOTH


async def test_a_failed_agent_run_also_drops_the_thread_read(check, monkeypatch):
    check.world.flags.criticality_mode = "gate"
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def history(user_id, turn_started):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    async def failing(*args, **kwargs):
        await asyncio.wait_for(started.wait(), 1)
        raise RuntimeError("model exploded")

    monkeypatch.setattr(pipeline, "_history_before_turn", history)
    monkeypatch.setattr(pipeline, "ainvoke_agent", failing)
    await check.ask()
    await asyncio.wait_for(cancelled.wait(), 1)
    assert check.calls == []


async def test_a_replay_drops_the_verdict_on_the_original_message(check, monkeypatch):
    check.world.flags.criticality_mode = "gate"
    check.world.checkpoint = _linkedin_turn()

    async def classify(prompt, context, **_kw):
        check.calls.append(prompt)
        return NON_CRITICAL if prompt.startswith("here is") else CRITICAL

    monkeypatch.setattr(criticality_client, "classify", classify)
    await check.ask(body="here is my profile")
    assert check.recorded[0][1] == CRITICAL and _sources(check) == BOTH


async def test_a_message_that_is_only_a_link_is_not_classified(check):
    check.world.flags.criticality_mode = "gate"
    await check.ask(body="https://linkedin.com/in/asha")
    assert check.calls == [] and check.cards == []
    assert check.recorded == [("gate", None, None)]


# --- recommendations come after the answer ---------------------------------------------

async def test_recommendations_are_computed_after_the_answer_is_sent(check, monkeypatch):
    seen = []

    async def recommend(user_id, query, users_words=None, **_):
        seen.append(list(check.world.sent))
        return []

    monkeypatch.setattr(pipeline, "compute_demo_recommendation", recommend)
    await check.ask()
    assert seen == [["the answer"]]


async def test_a_recommendation_failure_leaves_the_answer_and_status_alone(check, monkeypatch):
    async def boom(user_id, query, users_words=None, **_):
        raise RuntimeError("recommendations down")

    monkeypatch.setattr(pipeline, "compute_demo_recommendation", boom)
    await check.ask()
    assert check.world.sent == ["the answer"] and check.world.events[0].status == "SUCCESS" and check.cards == []


async def test_after_a_replay_the_carousels_quote_the_replayed_question(check):
    check.world.checkpoint = _linkedin_turn()
    await check.ask(body="linkedin.com/in/asha")
    assert {query for _, query in check.cards} == {"what roles suit me?"}


# --- the test score under the reply (FEATURE_CRITICALITY_SHOW_SCORE) ----------------------

def _note(text):
    return f"the answer\n\n_[test] Jev criticality: {text}_"


@pytest.mark.parametrize(("mode", "verdict", "expected", "cards"), [
    ("gate", CRITICAL, "0.95 (critical) · cards follow if there are any", BOTH),
    ("gate", UNCERTAIN, "0.70 (uncertain) · cards skipped", []),
    ("gate", NON_CRITICAL, "0.10 (non-critical) · cards skipped", []),
    ("gate", FAILED, "not available (timeout) · cards skipped", []),
    ("shadow", NON_CRITICAL, "0.10 (non-critical) · shadow mode, cards not affected", BOTH),
])
async def test_the_score_is_shown_under_the_answer(check, mode, verdict, expected, cards):
    check.world.flags.criticality_mode = mode
    check.world.flags.criticality_show_score = True
    check.verdict = verdict
    await check.ask()
    assert check.world.sent == [_note(expected)] and _sources(check) == cards
    assert check.recorded[0][:2] == (mode, verdict)


async def test_a_link_only_message_says_it_was_not_scored(check):
    check.world.flags.criticality_mode = "gate"
    check.world.flags.criticality_show_score = True
    await check.ask(body="https://example.com/menu")
    assert check.world.sent == [_note("not scored · cards skipped")]


@pytest.mark.parametrize(("demo", "mode"), [(False, "gate"), (False, "shadow"), (True, "off")])
async def test_no_score_for_other_numbers_or_with_the_check_off(check, demo, mode):
    check.world.flags.demo, check.world.flags.criticality_mode = demo, mode
    check.world.flags.criticality_show_score = True
    await check.ask()
    assert check.world.sent == ["the answer"] and check.calls == []


async def test_the_shown_score_waits_for_the_verdict(check, monkeypatch):
    check.world.flags.criticality_mode = "gate"
    check.world.flags.criticality_show_score = True
    release = asyncio.Event()

    async def pending(prompt, context, **_kw):
        await release.wait()
        return CRITICAL

    monkeypatch.setattr(criticality_client, "classify", pending)
    turn = asyncio.create_task(check.ask())
    done, _ = await asyncio.wait({turn}, timeout=0.2)
    assert not done and check.world.sent == []
    release.set()
    await asyncio.wait_for(turn, 1)
    assert check.world.sent == [_note("0.95 (critical) · cards follow if there are any")]


async def test_a_note_that_fails_still_sends_the_answer(check, monkeypatch):
    check.world.flags.criticality_mode = "gate"
    check.world.flags.criticality_show_score = True

    def broken(*args):
        raise RuntimeError("bug")

    monkeypatch.setattr(criticality_gate, "score_note", broken)
    await check.ask()
    assert check.world.sent == ["the answer"] and _sources(check) == BOTH


async def test_a_failed_turn_has_no_score(check):
    check.world.flags.criticality_mode = "gate"
    check.world.flags.criticality_show_score = True
    check.world.reply = RuntimeError("model exploded")
    await check.ask()
    assert check.world.sent == [pipeline.SOMETHING_WENT_WRONG]


async def test_recommendations_that_hang_are_stopped_at_the_turn_time_limit(check, monkeypatch, caplog):
    """The person's next message waits for this turn, so it must end."""
    async def hang(user_id, query, users_words=None, **_):
        await asyncio.Event().wait()

    monkeypatch.setattr(pipeline, "compute_demo_recommendation", hang)
    monkeypatch.setattr(pipeline, "get_agent_settings", lambda: SimpleNamespace(
        agent=SimpleNamespace(turn_timeout_seconds=1.2, still_working_seconds=60.0,
                              message_merge_seconds=0.0, message_merge_max_seconds=0.0)))
    await asyncio.wait_for(check.ask(), 5)
    assert check.world.sent == ["the answer"] and check.world.events[0].status == "SUCCESS"
    assert "recommendations timed out" in caplog.messages and pipeline._turn_locks == {}


# --- one score per turn: the cards follow get_answer's decision ---------------------------

def _researched(question):
    """A turn where get_answer researched `question` - the agent's own,
    complete wording, not what the user typed."""
    from wi_super_root.agent.answers.steps.context import RESEARCH_ARTIFACT_KIND
    return [_said("do I get to offset capital gains with losses of stocks sold this year?"),
            ToolMessage("answer", name="get_answer", tool_call_id="1",
                        artifact={"kind": RESEARCH_ARTIFACT_KIND, "question": "Can my stock losses offset capital gains?"}),
            AIMessage("answer")]


async def test_a_researched_question_is_scored_once_and_the_cards_follow_that_score(check, monkeypatch):
    """Live 2026-12-05: research ran on 0.84, then the cards re-scored the
    rewritten question without the conversation, got 0.53 and were skipped."""
    check.world.flags.criticality_mode = "gate"
    check.world.checkpoint = _researched("x")
    scores = iter([Verdict("r", "ok", "uncertain", 0.84, "v"), Verdict("r", "ok", "non_critical", 0.53, "v")])

    async def classify(prompt, context, **_kw):
        check.calls.append((prompt, context))
        return next(scores)

    monkeypatch.setattr(criticality_client, "classify", classify)
    monkeypatch.setattr(pipeline.get_agent_settings().agent, "research_threshold", 0.60)
    await check.ask(body="yes, sold them this year")
    assert len(check.calls) == 1                                          # never a second score
    assert _sources(check) == BOTH


async def test_the_cards_follow_get_answers_decision_even_on_a_low_score(check, monkeypatch):
    """A plan or a possible emergency is researched whatever the score - and
    gets the cards too: one decision for both."""
    check.world.flags.criticality_mode = "gate"
    check.verdict = NON_CRITICAL
    real_agent = pipeline.ainvoke_agent

    async def agent(user_id, from_number, body, inbound_message_id=None):
        await criticality_gate.classify_turn(body)
        criticality_gate.decided(True)                                    # step03: make_plan / urgent
        return await real_agent(user_id, from_number, body, inbound_message_id)

    monkeypatch.setattr(pipeline, "ainvoke_agent", agent)
    await check.ask()
    assert _sources(check) == BOTH


async def test_no_research_no_cards_even_when_the_score_alone_would_pass(check, monkeypatch):
    check.world.flags.criticality_mode = "gate"
    real_agent = pipeline.ainvoke_agent

    async def agent(user_id, from_number, body, inbound_message_id=None):
        await criticality_gate.classify_turn(body)
        criticality_gate.decided(False)
        return await real_agent(user_id, from_number, body, inbound_message_id)

    monkeypatch.setattr(pipeline, "ainvoke_agent", agent)
    await check.ask()
    assert check.cards == []


async def test_already_decided_cards_skip_their_own_relevance_checks(check, monkeypatch):
    check.world.flags.criticality_mode = "gate"
    seen = []

    async def recommend(user_id, query, users_words=None, **kw):
        seen.append(kw.get("decided"))
        return []

    monkeypatch.setattr(pipeline, "compute_demo_recommendation", recommend)
    await check.ask()
    assert seen == [True]


@pytest.mark.parametrize("mode,question,replayed,expected", [
    ("gate", "the same", False, False),
    ("gate", "rewritten by get_answer", False, False),     # its verdict stands
    ("gate", "an earlier question", True, True),           # the LinkedIn replay
    ("shadow", "rewritten", False, True),
])
async def test_only_a_replay_is_scored_again(mode, question, replayed, expected):
    classification = criticality_gate.Classification(mode, asyncio.get_running_loop().create_future())
    assert criticality_gate.needs_retarget(classification, question, "the same", replayed=replayed) is expected
    classification.history.cancel()
