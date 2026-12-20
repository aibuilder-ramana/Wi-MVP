"""criticality/context.py: what may leave for classification."""
from datetime import UTC, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from wi_common.config import FeatureFlags
from wi_super_root.agent.answers.criticality import context as criticality_context
from wi_super_root.agent.answers.criticality.context import added_before, earlier_messages, history_before, prompt_for
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.internal_api import SCHEDULED_TASK_NOTE


def now(text):
    """A message the user just sent (stamped with the time it arrived)."""
    return thread_messages.user_message(text)


def test_only_the_users_last_two_messages_are_taken_oldest_first():
    history = [
        thread_messages.summary_message("prefers mornings", 30),
        now("first"), AIMessage("reply one"),
        now("second"), ToolMessage("email body: secret", name="get_recent_emails", tool_call_id="1"),
        AIMessage("here is your email"), SystemMessage("internal"),
        now("third"), AIMessage("sure"),
    ]
    assert earlier_messages(history) == ["second", "third"]
    assert earlier_messages([]) == []


def test_text_wi_added_is_removed_or_skipped():
    history = [
        now("real one"),
        now("[Pending-action classifier: CONFIRM] yes send it"),
        now(f"{SCHEDULED_TASK_NOTE} summarise my inbox"),
        HumanMessage([{"type": "text", "text": "blocks"}], id=thread_messages.stamped_id()),
        now("https://www.linkedin.com/in/asha"),
    ]
    assert earlier_messages(history) == ["real one", "yes send it"]


def test_the_scheduled_task_marker_matches_the_note_the_agent_uses():
    assert SCHEDULED_TASK_NOTE.startswith(criticality_context.SCHEDULED_TASK_PREFIX)
    assert prompt_for(f"[Pending-action classifier: CANCEL] {SCHEDULED_TASK_NOTE} x") is None


@pytest.mark.parametrize("text", [
    "", "   ", "linkedin.com/in/asha-rao", "https://linkedin.com/in/asha ", "www.example.org/me\nhttp://x.y/z", "👍 http://a.co/b",
])
def test_nothing_to_judge(text):
    assert prompt_for(text) is None


def test_a_message_with_words_and_a_link_is_judged_and_long_ones_are_cut():
    assert prompt_for("is this job right for me? https://example.org/job") is not None
    assert len(prompt_for("a" * 5000)) == 2000
    assert len(earlier_messages([now("b" * 5000)])[0]) == 500


def test_only_messages_from_the_last_30_minutes_go_with_the_question():
    """A message from an hour ago is about something else (the ICU yesterday,
    the pizza question today): it would only skew the score."""
    hour_ago = HumanMessage("my dad is in the ICU", id=thread_messages.stamped_id(datetime.now(UTC) - timedelta(hours=1)))
    unstamped = HumanMessage("from before stamping", id="abc")
    assert earlier_messages([unstamped, hour_ago, now("good pizza nearby?")]) == ["good pizza nearby?"]


def test_the_history_before_a_replayed_question():
    history = [HumanMessage("a"), HumanMessage("b"), AIMessage("x"), HumanMessage("a"), HumanMessage("c")]
    assert history_before(history, "a") == history[:3]
    assert history_before(history, "zzz") == []


def test_only_messages_added_before_the_turn_started_are_its_history():
    started = datetime(2026, 11, 25, 12, 0, 0, 500_900, tzinfo=UTC)

    def at(delta):
        return HumanMessage("x", id=thread_messages.stamped_id(started + delta))

    unstamped = HumanMessage("old", id="abc")
    before = at(timedelta(milliseconds=-1))
    same_millisecond = at(timedelta())
    later = at(timedelta(seconds=1))
    assert added_before([unstamped, before, same_millisecond, later], started) == [unstamped, before]


@pytest.mark.parametrize(("setting", "phone", "mode"), [
    ("off", "+14155550100", "off"), ("shadow", "+14155550100", "shadow"), (" GATE ", "14155550100", "gate"),
    ("gaet", "+14155550100", "off"), ("", "+14155550100", "off"),
    ("gate", "+14155550199", "off"), ("shadow", None, "off"),
])
def test_the_mode_applies_only_to_demo_numbers_and_defaults_off(setting, phone, mode):
    flags = FeatureFlags(_env_file=None, criticality_mode=setting, DEMO_PHONE_ALLOWLIST="+1 415 555 0100")
    assert flags.criticality_mode_for(phone) == mode


def test_the_check_is_off_by_default(monkeypatch):
    monkeypatch.delenv("FEATURE_CRITICALITY_MODE", raising=False)
    assert FeatureFlags(_env_file=None).criticality_mode == "off"
    monkeypatch.setenv("FEATURE_CRITICALITY_MODE", "shadow")
    assert FeatureFlags(_env_file=None).criticality_mode == "shadow"


def test_the_agents_window_goes_too_cut_to_the_services_limits():
    long = "w" * 900
    history = [thread_messages.summary_message("x" * 3000, 30)]
    for n in range(12):
        history += [now(f"question {n}"), AIMessage(long if n == 11 else f"answer {n}"),
                    ToolMessage("email body: secret", name="search_emails", tool_call_id=str(n))]
    summary, pairs = criticality_context.conversation(history)
    assert len(summary) == criticality_context.MAX_SUMMARY_CHARS
    assert len(pairs) == criticality_context.MAX_CONVERSATION_MESSAGES and pairs[0] == ("user", "question 2")
    assert pairs[-1] == ("wi", "w" * criticality_context.MAX_CONVERSATION_CHARS)
    assert all("secret" not in text for _, text in pairs)


def test_with_all_users_the_mode_applies_to_everyone_on_both_channels():
    """Owner, 2026-12-14: website and WhatsApp users are the same - no allowlist."""
    flags = FeatureFlags(_env_file=None, criticality_mode="gate", criticality_all_users=True, DEMO_PHONE_ALLOWLIST="")
    assert flags.criticality_mode_for("+14155550199") == "gate" and flags.criticality_mode_for(None) == "gate"
    assert FeatureFlags(_env_file=None, criticality_mode="off", criticality_all_users=True).criticality_mode_for(None) == "off"


def test_get_answers_decision_and_its_question_are_recorded_for_the_turn():
    from wi_super_root.agent.answers.criticality import gate

    gate.decided(True, "not recorded: no turn is recording")
    with gate.recording_decision() as decisions:
        gate.decided(False, "first")
        gate.decided(True, "my lower back hurts after sitting; 3 weeks; better when I walk")
    assert decisions == [(False, "first"), (True, "my lower back hurts after sitting; 3 weeks; better when I walk")]


def test_the_expert_card_has_its_own_lower_line_than_research(monkeypatch):
    # Owner, 2026-12-19: "advice on applied AI agents" scored 0.52 - no research, but an expert.
    from wi_super_root.agent.answers.criticality import gate
    from wi_super_root.agent.answers.criticality.client import Verdict
    from wi_super_root.config import get_settings

    agent = get_settings().agent
    monkeypatch.setattr(agent, "research_threshold", 0.60)
    monkeypatch.setattr(agent, "expert_card_threshold", 0.45)
    verdict = lambda score: Verdict("r", "ok", score=score)  # noqa: E731
    assert gate.expert_follows(verdict(0.52)) and not gate.goes_deep(verdict(0.52))
    assert not gate.expert_follows(verdict(0.30)) and not gate.expert_follows(Verdict("r", "error"))
    monkeypatch.setattr(agent, "expert_card_threshold", 0.90)          # never above research's line
    assert gate.expert_follows(verdict(0.65))
    with gate.recording_decision() as decisions:
        gate.decided(False, "advice on applied AI agents", expert=True)
        gate.decided(True, "a plan")                                     # research always brings the expert
    assert decisions == [(True, "advice on applied AI agents"), (True, "a plan")]
