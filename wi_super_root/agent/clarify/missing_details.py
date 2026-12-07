"""The shared part of a tool asking for details it can't act without (an
email's recipient and content, an event's time, what to order) - kept
waiting like a draft, so the request isn't lost if the user says something
else first. Each use case keeps its own rules in its own file (email.py,
calendar.py, food.py); this is what they share:

1. ask(): the tool's question goes to the user exactly as written, and an
   "awaiting_details" item is saved (pending_agent_actions, like a draft)
   with what the user asked for, what is already known and what Wi asked.
2. The reply router (agent/reply/router.py) reads the user's next message
   against everything waiting: one that gives any of the details answers
   it, even after something else in between; "never mind" drops it.
3. The answer is handled in code (agent/clarify/__init__.answer): fill()
   - one narrow fast-model call - turns it into the tool's fields, and the
   use case drafts (shown with Yes / No) or asks ONCE more for what is still
   missing. What code can't finish (a recipient to look up, a food search)
   goes to the agent with a note, and the agent calls the tool again:
   recall() gives it what was already given, done() finishes the request.

Live 2026-12-04: "Send an email to my landlord" -> "What should it say?" ->
an unrelated question -> the email request was gone.
"""
import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import PendingActionStatus
from wi_common.db.session import db_manager
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.waiting import open_items
from wi_super_root.agent.waiting import store as pending
from wi_super_root.agent.waiting.store import AWAITING_KIND, create_pending_action

logger = logging.getLogger("wi_super_root.agent.clarify.missing_details")

TOOL_QUESTION_KIND = "tool_question"   # the verbatim artifact a tool's question goes out as
OPTION_BUTTONS = 2                     # two likely answers and [Never mind]
FILL_MAX_OUTPUT_TOKENS = 600


@dataclass(frozen=True)
class Detail:
    key: str
    ask: str
    options: tuple[str, ...] = ()      # likely answers, offered as buttons when it is the only thing asked


def missing(details: Sequence[Detail], given: dict[str, str]) -> list[Detail]:
    """The details a tool can't act without that the call left empty."""
    return [d for d in details if not str(given.get(d.key) or "").strip()]


def question(action: str, needed: Sequence[Detail]) -> str:
    if len(needed) == 1:
        return needed[0].ask
    lines = "\n".join(f"{i}. {d.ask}" for i, d in enumerate(needed, 1))
    return f"For {action}, I need:\n{lines}"


USER_TURNS = 3


def _normalize(text: str) -> str:
    return " ".join(text.split()).strip().strip(".,!?;:\"'").lower()


def quoted_in(quote: str, text: str) -> bool:
    """The words really appear in the text (spacing, case and end
    punctuation aside)."""
    q = _normalize(quote)
    return len(q) >= 2 and q in _normalize(text)


def said_by_user(quote: str, state: dict[str, Any]) -> bool:
    """The words really appear in the user's own recent messages - so a
    detail the model made up (an email's content, a time) never counts as
    given (live, it drafted an email nobody had said anything about)."""
    recent = memory_context.recent_exchanges(state.get("messages") or [], USER_TURNS, users_only=True)
    # A button tap ("Just suggest") is never content: live, the agent quoted it
    # as an email's body.
    from wi_super_root.agent.answers.plan import TAP_MESSAGES  # noqa: PLC0415 - agent.tools imports this module
    taps = frozenset(TAP_MESSAGES.values())
    return quoted_in(quote, " ".join(e.text for e in recent if e.text.strip() not in taps))


def _latest_user_words(messages: Sequence[Any]) -> str:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return memory_context.user_text(message.content)
    return ""


async def ask(  # noqa: PLR0913 - the waiting request's parts
    user_id: Any, tool: str, action: str, needed: Sequence[Detail], state: dict[str, Any],
    known: dict[str, str] | None = None, *, request: str = "", again: bool = False,
) -> tuple[str, dict[str, Any]]:
    """The question, sent as it is, and the request kept waiting for the
    answer - with what is already known, so it isn't asked again (live, the
    recipient given at the start was lost by the time the content came).
    again: asked a second time, from code - the next miss goes to the agent."""
    text = question(action, needed)
    await open_items.park_older(user_id, AWAITING_KIND)
    options = list(needed[0].options[:OPTION_BUTTONS]) if len(needed) == 1 else []
    item = await create_pending_action(user_id, AWAITING_KIND, {
        "tool": tool, "action": action, "question": text,
        "request": (request or _latest_user_words(state.get("messages") or []))[:500],
        "needs": [d.key for d in needed],
        "known": {key: value for key, value in (known or {}).items() if str(value or "").strip()},
        "again": again, "options": options,
    }, open_items.ttl_for(AWAITING_KIND))
    ref = pending.ref(item)
    buttons = [*open_items.option_buttons(ref, options), open_items.button(ref, "n", "Never mind")]
    return text, {"kind": TOOL_QUESTION_KIND, "text": text,
                  "buttons": [{"id": b["id"], "title": b["title"]} for b in buttons]}


async def recall(user_id: Any, tool: str) -> dict[str, str]:
    """What the user already gave for this tool's request that is still
    waiting - the tool fills its empty fields from it, so nothing is asked
    twice (live, the recipient was lost by the time the content came)."""
    async with db_manager.session() as session:
        for row in await pending.live_items(session, user_id):
            payload = row.payload or {}
            if row.kind == AWAITING_KIND and payload.get("tool") == tool:
                return {str(k): str(v) for k, v in (payload.get("known") or {}).items()}
    return {}


async def done(user_id: Any, tool: str) -> None:
    """The tool acted: its waiting request is finished."""
    async with db_manager.session() as session:
        for row in await pending.live_items(session, user_id):
            if row.kind == AWAITING_KIND and (row.payload or {}).get("tool") == tool:
                row.status = PendingActionStatus.EXECUTED
        await session.commit()


@dataclass(frozen=True)
class Waiting:
    """A waiting request and the user's answer to it, as code sees them."""
    tool: str
    action: str
    request: str              # what they asked for, in their words
    asked: str                # what Wi asked
    known: dict[str, str]     # what was already given
    again: bool               # already asked twice
    reply: str                # the user's answer, as typed

    @classmethod
    def of(cls, payload: dict[str, Any], reply: str) -> "Waiting":
        return cls(str(payload.get("tool") or ""), str(payload.get("action") or ""),
                   str(payload.get("request") or ""), str(payload.get("question") or ""),
                   {str(k): str(v) for k, v in (payload.get("known") or {}).items()},
                   bool(payload.get("again")), reply)

    @property
    def users_words(self) -> str:
        """Everything the user said for this request - a filled detail
        counts only if its quote is in here."""
        return f"{self.request}\n{self.reply}"

    def prompt(self, extra: str = "") -> str:
        known = "; ".join(f"{k}: {v}" for k, v in self.known.items()) or "nothing"
        return (f"What the user asked for: {self.request or '(not recorded)'}\n"
                f"Already known: {known}\n{extra}"
                f"What Wi asked them: {self.asked}\n"
                f"Their answer: {self.reply[:1000]}")


@dataclass(frozen=True)
class Settled:
    """What the user's answer leads to, decided in code from the filled
    fields (each use case's settle()) - the same for production and evals:
        draft   everything is there and checks out: show the draft
        ask     something is still missing: ask once more (needed, known)
        agent   code can't finish it: the agent carries it on"""
    outcome: str
    fields: dict[str, Any]
    needed: tuple[Detail, ...] = ()
    known: dict[str, str] | None = None


async def fill(user_id: uuid.UUID, system: str, prompt: str, fields: Sequence[str]) -> dict[str, str] | None:
    """One narrow call (fast model, structured output, metered as
    agent.clarify under the daily budget): the use case's fields from the
    user's answer, each "" when not given. None on any failure - the agent
    carries the request on instead."""
    schema = {
        "type": "json_schema",
        "json_schema": {
            "name": "missing_details", "strict": True,
            "schema": {"type": "object", "additionalProperties": False, "required": list(fields),
                       "properties": {f: {"type": "string"} for f in fields}},
        },
    }
    try:
        client = fast_client(LLMUsage(Feature.AGENT_CLARIFY, user_id))
        data = json.loads(await acomplete(client, system, prompt, FILL_MAX_OUTPUT_TOKENS, schema, 0.0))
    except Exception:
        logger.exception("filling the missing details failed, the agent carries the request on")
        return None
    return {f: str(data.get(f) or "").strip() for f in fields}
