"""agent/memory/chat/window.py: how much of the conversation each part of Wi
sees (docs/agent/MEMORY_DESIGN.md layer 3, phase P0)."""
from datetime import UTC, datetime, timedelta

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import window as context


def _turn(n, with_tool=False):
    """One turn: the user's message, maybe a tool call and its result, Wi's reply."""
    messages = [HumanMessage(f"question {n}", id=f"h{n}")]
    if with_tool:
        messages += [
            AIMessage("", tool_calls=[{"name": "search_emails", "args": {}, "id": f"c{n}"}], id=f"a{n}"),
            ToolMessage(f"email list {n}", tool_call_id=f"c{n}", name="search_emails", id=f"t{n}"),
        ]
    return [*messages, AIMessage(f"answer {n}", id=f"r{n}")]


def _thread(turns, with_tool=True):
    summary = thread_messages.summary_message("prefers mornings", 30)
    return [summary, *[m for n in range(1, turns + 1) for m in _turn(n, with_tool)]]


# --- the agent's window -------------------------------------------------------------

def test_the_agent_gets_the_summary_and_the_turns_from_a_start_that_moves_every_ten():
    # Owner, 2026-12-30: the window's start moves every 10 turns, not every turn, so what the
    # model sees reads the same from message to message (10 to 19 turns).
    window = context.agent_window(_thread(15))
    assert thread_messages.is_summary(window[0])
    questions = [m.content for m in window if isinstance(m, HumanMessage)]
    assert questions == [f"question {n}" for n in range(1, 16)]                 # 15 turns: all of them
    later = [m.content for m in context.agent_window(_thread(25)) if isinstance(m, HumanMessage)]
    assert later == [f"question {n}" for n in range(11, 26)]                    # 25 turns: from turn 11


def test_the_window_start_moves_only_every_ten_turns():
    starts = [context.window_start(n) for n in range(1, 42)]
    assert starts[:19] == [0] * 19 and starts[19:29] == [10] * 10 and starts[29:39] == [20] * 10
    for n in range(1, 60):
        assert 1 <= n - context.window_start(n) <= 19 and (n < 10 or n - context.window_start(n) >= 10)


def test_every_tool_call_keeps_its_result_and_only_recent_results_are_sent_in_full():
    window = context.agent_window(_thread(15))
    calls = {c["id"] for m in window if isinstance(m, AIMessage) for c in m.tool_calls}
    results = {m.tool_call_id: m.content for m in window if isinstance(m, ToolMessage)}
    assert calls == set(results)                                           # the model API needs every pair
    assert results["c15"] == "email list 15" and results["c14"] == "email list 14"   # last 2 turns
    assert results["c13"] == context.OLD_TOOL_RESULT and results["c6"] == context.OLD_TOOL_RESULT


def test_a_short_thread_is_sent_whole_and_the_stored_thread_is_untouched():
    thread = _thread(3)
    window = context.agent_window(thread)
    assert len(window) == len(thread) and window[0] is thread[0]
    assert thread[3].content == "email list 1"                             # not modified in place
    assert window[3].content == context.OLD_TOOL_RESULT


def test_the_agent_prompt_uses_the_window():
    prompt = graph_module._prompt_with_date(False)
    sent = prompt({"messages": _thread(15), "timezone": "Asia/Kolkata", "profile": ""})
    assert isinstance(sent[0], SystemMessage) and "You are Wi" in sent[0].content
    assert [m.content for m in sent if isinstance(m, HumanMessage)][0] == "question 1"     # 15 turns: all
    humans = [i for i, m in enumerate(sent) if isinstance(m, HumanMessage)]
    assert sent[humans[-2]].content.startswith("<turn_context>")   # just before the latest user message


# --- the helpers' view -------------------------------------------------------------

def test_helpers_get_the_users_and_wis_words_only():
    thread = [
        *_turn(1, with_tool=True),
        HumanMessage("[Pending-action classifier: CONFIRM] yes send it"),
        AIMessage([{"type": "text", "text": "Sent."}, {"type": "tool_use", "id": "x"}]),
    ]
    found = context.recent_exchanges(thread, 5)
    assert [(e.role, e.text) for e in found] == [
        ("user", "question 1"), ("wi", "answer 1"), ("user", "yes send it"), ("wi", "Sent."),
    ]                                                   # no tool result, no Wi note, no empty tool-call message
    assert context.as_text(found).splitlines()[0] == "User: question 1"


def test_only_the_last_turns_are_taken():
    found = context.recent_exchanges(_thread(5), context.CLARIFY_TURNS)
    assert [e.text for e in found if e.role == "user"] == ["question 3", "question 4", "question 5"]
    assert [e.text for e in context.recent_exchanges(_thread(5), 2, users_only=True)] == ["question 4", "question 5"]
    assert context.recent_exchanges([], 3) == []


def test_criticality_gets_recent_user_messages_only():
    now = datetime.now(UTC)

    def said(text, minutes):
        return HumanMessage(text, id=thread_messages.stamped_id(now - timedelta(minutes=minutes)))

    thread = [said("ICU yesterday", 60 * 20), said("a", 25), AIMessage("wi"), said("b", 10), said("c", 1)]
    assert context.recent_user_messages(thread, now=now) == ["b", "c"]            # last 2, newest last
    assert context.recent_user_messages(thread[:2], now=now) == ["a"]             # yesterday is out
    assert context.recent_user_messages([said("x" * 900, 1)], now=now) == ["x" * 500]


def test_scheduled_task_runs_and_wi_notes_are_not_the_users_words():
    assert context.user_text("[Scheduled task the user set up earlier - do it now] summarise") == ""
    assert context.user_text('[The user is answering Wi\'s clarifying questions about "x". Answer it.] from Pune') == "from Pune"
    assert context.user_text("[details they gave: budget: 20k] [Pending-action classifier: CANCEL] no") == "no"
    assert context.user_text(["not", "text"]) == ""


# --- the shared helpers' view: about the user, and the agent's window as words ---

def test_about_the_user_is_identity_then_preferences_then_matched_memories():
    text = context.about_user_text("Lives in: Pune", ("Reply in Hindi",), ("Daughter Anya is 7",))
    assert text.splitlines() == ["Lives in: Pune", "Preference: Reply in Hindi", "Remembers: Daughter Anya is 7"]
    assert context.about_user_text("", (), ()) == ""


def test_the_conversation_window_is_the_agents_own_turns_without_tool_results():
    summary, found = context.conversation_window(_thread(15))
    assert summary == "prefers mornings"
    users = [e.text for e in found if e.role == "user"]
    assert users == [f"question {n}" for n in range(6, 16)]                     # the agent's last 10 turns
    assert not any("email list" in e.text for e in found)                       # tool results never leave
