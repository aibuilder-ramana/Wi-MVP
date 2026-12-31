"""How much of the conversation each part of Wi sees - the one place that
decides it (docs/agent/MEMORY_DESIGN.md, layer 3 "recent conversation", phase P0).

The thread in Postgres keeps everything (agent/memory/chat/checkpoints.py, 30 days,
then a summary - retention.py). What goes into a prompt is decided here:

    the agent          older-turns summary + the last AGENT_TURNS turns;
                       tool results only from the last TOOL_RESULT_TURNS
                       turns (older ones are replaced by a short note)
    clarify            last CLARIFY_TURNS turns, the user's and Wi's words
    yes/no classifier  last CONFIRM_TURNS turns
    criticality        the agent's own window (conversation_window: the
                       summary and the last AGENT_TURNS turns, the user's and
                       Wi's words) and about_user_text; for bundles before
                       v1.2, still the user's last CRITICALITY_MESSAGES
                       messages from the last CRITICALITY_WITHIN
    quick web answer   the user's words in the last QUICK_ANSWER_TURNS turns
                       (it searches the web with them; Wi's replies can quote
                       email or calendar content)

A turn starts at a message from the user and runs to the next one: Wi's
tool calls, their results and Wi's reply. The helpers only ever get the
user's and Wi's words: never tool results (email, calendar and web
content stay out - MEMORY_DESIGN hard rule 1), never Wi's notes on a
message, never a scheduled-task run.
"""
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, ToolMessage

from wi_super_root.agent.memory.chat import messages as thread_messages

AGENT_TURNS = 10
TOOL_RESULT_TURNS = 2
CLARIFY_TURNS = 3
CONFIRM_TURNS = 2
QUICK_ANSWER_TURNS = 2
CRITICALITY_MESSAGES = 2
CRITICALITY_WITHIN = timedelta(minutes=30)
CRITICALITY_CHARS = 500
_HELPER_CHARS = 600          # one message, in a helper's prompt

OLD_TOOL_RESULT = "(Result from an earlier turn, not kept - run the tool again if it is needed.)"

# Text Wi itself puts in front of the user's words (graph.ainvoke_agent).
_WI_NOTE = re.compile(r"^\s*\[(?:Pending-action classifier|Criticality|details they gave|not given|The user is answering)[^\]]*\]\s*")
# The start of internal_api.SCHEDULED_TASK_NOTE (which imports the pipeline,
# so it can't be imported here; a test keeps the two in step).
SCHEDULED_TASK_PREFIX = "[Scheduled task the user set up earlier"
# The start of internal_api.REPLAY_NOTE: the request that waited for Google, run again once
# it connected. Hidden like a scheduled task - the user's own message is already in the
# chat above (owner, 2026-12-30: "no need to send the message again").
REPLAY_PREFIX = "[Google is connected now"


@dataclass(frozen=True)
class Exchange:
    role: str      # "user" or "wi"
    text: str
    at: datetime | None = None
    request_id: str | None = None


def user_text(content: Any) -> str:
    """The user's own words in a message, or "" if Wi wrote it (a
    scheduled-task run). Wi's bracketed notes in front are removed."""
    if not isinstance(content, str):
        return ""
    text = content
    while (stripped := _WI_NOTE.sub("", text, count=1)) != text:
        text = stripped
    text = text.strip()
    return "" if text.startswith((SCHEDULED_TASK_PREFIX, REPLAY_PREFIX)) else text


def _wi_text(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, list):
        content = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return str(content or "").strip()


def turn_starts(messages: Sequence[BaseMessage]) -> list[int]:
    return [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]


def exchanges(messages: Sequence[BaseMessage]) -> list[Exchange]:
    """The user's and Wi's words, oldest first. Tool calls, tool results and
    the summary are left out."""
    found: list[Exchange] = []
    request_id = None
    for message in messages:
        if isinstance(message, HumanMessage):
            request_id = message.response_metadata.get("wi_request")
            if text := user_text(message.content):
                found.append(Exchange("user", text, thread_messages.stamped_time(message)))
        elif isinstance(message, AIMessage) and (text := _wi_text(message)):
            found.append(Exchange("wi", text, thread_messages.stamped_time(message), request_id))
    return found


def recent_exchanges(messages: Sequence[BaseMessage], turns: int, *, users_only: bool = False) -> list[Exchange]:
    """The user's and Wi's words in the last `turns` turns of `messages`
    (only the user's with users_only: for anything that leaves for the web)."""
    starts = turn_starts(messages)
    if not starts:
        return []
    found = exchanges(messages[starts[-turns] if len(starts) >= turns else starts[0]:])
    return [e for e in found if e.role == "user"] if users_only else found


def as_text(found: Sequence[Exchange], limit: int = _HELPER_CHARS) -> str:
    """For a helper's prompt: one line per message, oldest first."""
    return "\n".join(f"{'User' if e.role == 'user' else 'Wi'}: {e.text[:limit]}" for e in found)


def recent_user_messages(  # noqa: PLR0913 - the policy's knobs, all keyword-only
    messages: Sequence[BaseMessage], *, count: int = CRITICALITY_MESSAGES, within: timedelta = CRITICALITY_WITHIN,
    now: datetime | None = None, limit: int = CRITICALITY_CHARS, keep: Callable[[str], bool] | None = None,
) -> list[str]:
    """For criticality: the user's last `count` messages from the last
    `within`, oldest first (`keep` filters which may be sent at all). An
    older message is about something else, so it would only skew the
    score; one with no time stamp predates stamping, so it is old."""
    since = (now or datetime.now(UTC)) - within
    users = [
        e for e in exchanges(messages)
        if e.role == "user" and e.at is not None and e.at >= since and (keep is None or keep(e.text))
    ]
    return [e.text[:limit] for e in users[-count:]]


def about_user_text(identity: str, preferences: Sequence[str] = (), memories: Sequence[str] = ()) -> str:
    """What Wi knows about the user, as plain lines: identity (users table),
    then every preference, then the memories that match this message. The
    one version the helpers get (clarify, criticality) - the agent's prompt
    has the same parts with its own wording (identity / preferences /
    memory .prompt_section). Never the name, email or phone."""
    lines = [identity.strip()] if identity.strip() else []
    lines += [f"Preference: {p}" for p in preferences if p.strip()]
    lines += [f"Remembers: {m}" for m in memories if m.strip()]
    return "\n".join(lines)


def conversation_window(messages: Sequence[BaseMessage], turns: int = AGENT_TURNS) -> tuple[str, list[Exchange]]:
    """The agent's window as words only: the older-turns summary, and the
    user's and Wi's messages in the last `turns` turns (no tool calls or
    results - email and calendar content never leave this way)."""
    return thread_messages.previous_summary(messages), recent_exchanges(messages, turns)


def window_start(total_turns: int, turns: int = AGENT_TURNS) -> int:
    """The first turn the agent is sent, of `total_turns`: it moves only every `turns` turns, so
    between 10 and 19 turns go (with turns=10) and the start of the conversation the model sees
    reads the same message to message - the model provider reuses an unchanged prompt start
    (owner, 2026-12-30; research: docs/research/reports/Per turn prompt assembly for Wi.md). A
    window sliding by one turn made every message's conversation new."""
    if total_turns <= turns:
        return 0
    return ((total_turns - turns) // turns) * turns


def agent_window(messages: Sequence[AnyMessage], turns: int = AGENT_TURNS, tool_turns: int = TOOL_RESULT_TURNS) -> list[AnyMessage]:
    """What the agent's model is sent from the thread: the older-turns
    summary, then the turns from window_start: the last `turns` to `2 * turns - 1`. Every turn is whole, so a tool
    call always comes with its result. Tool results older than the last
    `tool_turns` turns are replaced by OLD_TOOL_RESULT: they are usually
    the bulk of the tokens (email lists, research answers), and the model
    can run the tool again. The stored thread is not changed."""
    summary = [m for m in messages if thread_messages.is_summary(m)]
    starts = turn_starts(messages)
    if len(starts) > turns:
        kept = list(messages[starts[window_start(len(starts), turns)]:])
    else:
        kept = [m for m in messages if not thread_messages.is_summary(m)]
    kept_starts = turn_starts(kept)
    keep_results_from = kept_starts[-tool_turns] if len(kept_starts) >= tool_turns else 0
    window: list[AnyMessage] = []
    for index, message in enumerate(kept):
        if isinstance(message, ToolMessage) and index < keep_results_from:
            message = message.model_copy(update={"content": OLD_TOOL_RESULT, "artifact": None})
        window.append(message)
    return [*summary, *window]


async def load_thread(graph: Any, thread_id: str) -> list[BaseMessage]:
    """The thread's messages, from its latest checkpoint."""
    snapshot = await graph.aget_state({"configurable": {"thread_id": thread_id}})
    return list((getattr(snapshot, "values", None) or {}).get("messages") or [])
