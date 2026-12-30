"""The agent's model has no clock: "tell me about Diwali" in 2026 was answered with 2023's date.
The date goes in the turn context, just before the latest message, never in the system message:
a clock near the top made the whole prompt new every minute (owner, 2026-12-30)."""
from datetime import UTC, datetime, timedelta

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from wi_super_root.agent import graph as graph_module

SAT_NOV_7 = datetime(2026, 11, 7, 13, 0, tzinfo=UTC)


def test_now_states_the_date_and_the_rules_say_how_to_use_it():
    assert graph_module.now_text(SAT_NOV_7) == "Saturday, November 7, 2026, 13:00 UTC"
    assert "never answer with a past year's dates" in graph_module.time_rules(None)


def test_the_pinned_base_prompts_are_untouched_by_the_date():
    assert "Today's date" not in graph_module.build_system_prompt(False)
    assert "<now>" not in graph_module.build_system_prompt(True)


def test_the_system_message_then_the_conversation_then_the_turn_context_then_the_message():
    prompt = graph_module._prompt_with_date(True)
    history = [HumanMessage(content="hi"), AIMessage(content="Hello"), HumanMessage(content="tell me about diwali")]
    messages = prompt({"messages": history, "recalled": "- Daughter Anya is 7"})
    assert isinstance(messages[0], SystemMessage) and messages[0].content.startswith(graph_module.build_system_prompt(True))
    assert "</now>" not in messages[0].content                       # the clock is never in the system message
    assert messages[1:3] == history[:2] and messages[-1] == history[-1]
    context = messages[-2].content
    assert context.startswith("<turn_context>\n<now>") and "<recalled>\n- Daughter Anya is 7\n</recalled>" in context


def test_the_prompt_is_the_same_minute_to_minute_up_to_the_turn_context(monkeypatch):
    # The provider reuses an unchanged start of the prompt (cheaper, faster): 21:04 and 21:05
    # must read the same until <turn_context>.
    state = {"messages": [HumanMessage(content="a"), AIMessage(content="b"), HumanMessage(content="c")],
             "timezone": "Asia/Kolkata", "profile": "Lives in: Pune", "memory": "\n\nprefs", "recalled": "- x"}
    prompt = graph_module._prompt_with_date(False)
    monkeypatch.setattr(graph_module, "now_text", lambda now=None, tz=None: "21:04")
    first = prompt(state)
    monkeypatch.setattr(graph_module, "now_text", lambda now=None, tz=None: "21:05")
    later = prompt({**state, "recalled": "- y"})
    assert first[:-2] == later[:-2] and first[-1] == later[-1] and first[-2] != later[-2]


def test_the_date_is_read_at_call_time_not_import_time():
    prompt = graph_module._prompt_with_date(False)
    one = prompt({"messages": [HumanMessage(content="q")]})[-2].content
    assert "<now>" in one and str(datetime.now(UTC).year) in one or str((datetime.now(UTC) + timedelta(days=1)).year) in one


def test_with_no_user_message_the_turn_context_goes_last():
    assert graph_module.with_turn_context([], "<turn_context></turn_context>")[-1].content == "<turn_context></turn_context>"


def test_what_still_waits_on_the_user_is_in_the_turn_context_not_the_system_message():
    """Owner, 2026-12-30: one list of waiting items in each prompt, brought up only when the message is about it."""
    from wi_super_root.agent.system_prompt import TURN_CONTEXT_RULE  # noqa: PLC0415

    state = {"timezone": "Asia/Kolkata", "waiting": "- Email to Raj\n- Wi's questions about your trip"}
    context = graph_module.turn_context(state)
    assert "<waiting>\n- Email to Raj\n- Wi's questions about your trip\n</waiting>" in context
    assert "<waiting>" not in graph_module.turn_context({"timezone": "Asia/Kolkata"})
    assert "<waiting>" in TURN_CONTEXT_RULE and "never remind them of it otherwise" in TURN_CONTEXT_RULE
