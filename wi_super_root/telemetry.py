"""Live OpenTelemetry instruments for the WhatsApp agent. Labels are
bounded, code-defined values: reply status and tool name, never a user id
or message text."""
import time
import uuid
from typing import Any

from langchain_core.callbacks import AsyncCallbackHandler

from wi_common.telemetry import get_meter

_meter = get_meter("wi.agent")

replies = _meter.create_counter("wi.agent.replies", unit="{reply}", description="Agent replies, by final status")
reply_duration = _meter.create_histogram(
    "wi.agent.reply.duration", unit="s", description="Inbound message to reply ready, by final status",
)
chat_retention = _meter.create_counter(
    "wi.agent.chat_retention", unit="{thread}",
    description="Chat retention per thread: compacted, kept, deleted, active, empty, failed",
)
recommendation_duration = _meter.create_histogram(
    "wi.agent.recommendation.duration", unit="s",
    description="Time to compute demo recommendations after the answer, by criticality mode",
)
memory_writes = _meter.create_counter(
    "wi.agent.memory.writes", unit="{memory}",
    description="What Wi remembers: remember (added, replaced, or why refused) and forget (deleted), never the text",
)
reply_decisions = _meter.create_counter(
    "wi.agent.reply.decisions", unit="{message}",
    description="What the reply router decided for each message (answer by item kind, which, ack, rubbish, new, modify) - never the text",
)
draft_outcome = _meter.create_counter(
    "wi.agent.draft.outcome", unit="{draft}",
    description="How each draft ended, by kind: confirmed, cancelled, late (answered after it was settled or expired), "
                "superseded (replaced by an edit) - never the content",
)
draft_time_to_answer = _meter.create_histogram(
    "wi.agent.draft.time_to_answer", unit="s",
    description="Draft shown to the user's yes / no, by kind and answer: very fast yeses everywhere = rubber-stamping",
)
email_undo = _meter.create_counter(
    "wi.agent.email.undo", unit="{email}",
    description="Undo for email (agent/waiting/undo_send.py): queued, sent, undone, too_late",
)
clarify_second_reading = _meter.create_counter(
    "wi.agent.clarify.second_reading", unit="{question}",
    description="Second reading on high-stakes questions (agent/clarify/question.py): added, nothing, failed; asked = questions it added that were asked",
)
turn_lock = _meter.create_counter(
    "wi.agent.turn.lock", unit="{turn}",
    description="The cross-process per-person turn lock (whatsapp/turn_lock.py): held, timed_out, no_database",
)
out_of_steps = _meter.create_counter(
    "wi.agent.out_of_steps", unit="{turn}",
    description="Turns that hit AGENT_MAX_TOOL_ROUNDS and got the out-of-steps reply",
)
turns_recovered = _meter.create_counter(
    "wi.agent.turns.recovered", unit="{person}",
    description="People whose turn a restart cut off, by outcome: resumed, apologised, failed",
)
criticality_decisions = _meter.create_counter(
    "wi.agent.criticality.decisions", unit="{turn}",
    description="Turns checked for criticality, by mode, band, status and action (ran, skipped)",
)
recommendation_outcomes = _meter.create_counter(
    "wi.agent.recommendation.outcomes", unit="{turn}",
    description="Per source (circle, expert) on a checked turn: produced a carousel, none, or skipped",
)
shadow_disagreements = _meter.create_counter(
    "wi.agent.criticality.shadow_disagreements", unit="{carousel}",
    description="Shadow mode: a carousel was produced for a request judged not critical",
)
messages_merged = _meter.create_counter(
    "wi.agent.messages_merged", unit="{message}",
    description="Messages answered together with an earlier one from the same person (whatsapp/inbox.py)",
)
turns_queued = _meter.create_counter(
    "wi.agent.turns.queued", unit="{message}",
    description="Messages that waited for the same person's previous message to be answered first",
)
turns_in_progress = _meter.create_up_down_counter(
    "wi.agent.turns.in_progress", unit="{turn}", description="Messages being answered right now, in this process",
)
turn_wait = _meter.create_histogram(
    "wi.agent.turn.wait", unit="s",
    description="Time a message waited for the same person's previous message to finish before its own turn began",
)
still_working_sent = _meter.create_counter(
    "wi.agent.still_working.sent", unit="{message}", description="'Still working on it' notes sent for a slow answer",
)
_tool_calls = _meter.create_counter("wi.agent.tool.calls", unit="{call}", description="Tool calls, by tool and outcome")
_tool_duration = _meter.create_histogram("wi.agent.tool.duration", unit="s", description="Tool call time, by tool")


class ToolMetricsCallback(AsyncCallbackHandler):
    """Counts and times every tool the agent calls in one run. Pass in the
    run's config: callbacks=[ToolMetricsCallback()]."""

    def __init__(self) -> None:
        self._started: dict[uuid.UUID, tuple[str, float]] = {}

    async def on_tool_start(
        self, serialized: dict[str, Any], input_str: str, *, run_id: uuid.UUID, **kwargs: Any,
    ) -> None:
        self._started[run_id] = (str((serialized or {}).get("name") or "unknown"), time.monotonic())

    def _finish(self, run_id: uuid.UUID, outcome: str) -> None:
        name, started = self._started.pop(run_id, ("unknown", time.monotonic()))
        _tool_calls.add(1, {"tool": name, "outcome": outcome})
        _tool_duration.record(time.monotonic() - started, {"tool": name})

    async def on_tool_end(self, output: Any, *, run_id: uuid.UUID, **kwargs: Any) -> None:
        self._finish(run_id, "ok")

    async def on_tool_error(self, error: BaseException, *, run_id: uuid.UUID, **kwargs: Any) -> None:
        self._finish(run_id, "error")
