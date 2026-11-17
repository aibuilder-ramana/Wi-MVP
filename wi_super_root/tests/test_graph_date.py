"""The agent's model has no clock: "tell me about Diwali" in 2026 was answered with 2023's date."""
from datetime import datetime, timezone

from langchain_core.messages import HumanMessage, SystemMessage

from wi_super_root.agent import graph as graph_module

SAT_NOV_7 = datetime(2026, 11, 7, 13, 0, tzinfo=timezone.utc)


def test_the_prompt_states_todays_date_and_how_to_use_it():
    text = graph_module.with_current_date("BASE PROMPT", SAT_NOV_7)
    assert text.startswith("BASE PROMPT\n\n") and "Today's date is Saturday, November 7, 2026" in text
    assert "never answer with a past year's dates" in text


def test_the_pinned_base_prompts_are_untouched_by_the_date():
    assert "Today's date" not in graph_module.build_system_prompt(False)
    assert "Today's date" not in graph_module.build_system_prompt(True)


def test_every_model_call_gets_a_fresh_system_message_then_the_conversation():
    prompt = graph_module._prompt_with_date(True)
    history = [HumanMessage(content="tell me about diwali in India")]
    messages = prompt({"messages": history})
    assert isinstance(messages[0], SystemMessage) and "Today's date is" in messages[0].content
    assert messages[0].content.startswith(graph_module.build_system_prompt(True))
    assert messages[1:] == history


def test_the_date_is_read_at_call_time_not_import_time(monkeypatch):
    seen = []
    monkeypatch.setattr(graph_module, "with_current_date", lambda base, now=None, tz_name=None: seen.append(base) or base)
    prompt = graph_module._prompt_with_date(False)
    prompt({"messages": []})
    prompt({"messages": []})
    assert len(seen) == 2
