"""Clarification inside get_answer: understand the question first, then ask
only for what would change the answer AND is costly to guess - once - and
assume (and say) the rest.

It runs only from get_answer (agent/tools/answers/get_answer_tool.py), so
preferences, small talk, facts and actions (email, calendar, reminders,
food - they have their own drafts and confirmations) are never asked
about here. It runs before any criticality score (get_answer scores the
complete question afterwards).

One fast-model call UNDERSTANDS this question (no fixed list of questions
per topic - each question decides its own) and returns:
    kind        a short generic label ("tax on investments") - for logs
    complexity  instant | simple | multi_step | goal
    urgent      a possible emergency
    known       facts already given, each with the exact words it is
                known from (their messages, or what Wi knows about them:
                where they live and their time zone count - Wi never asks
                for the country it can see)
    missing     facts not known, most important first, each with how the
                answer would change and the cost of guessing wrong (low,
                medium, high), the question to ask and what to assume

Code then decides, so the rules hold whatever the model says:
- a fact is known only if its quote really appears in the user's own
  messages or in what Wi knows about them;
- asked: only missing facts whose wrong guess is costly ("high") and that
  change the answer, at most MAX_QUESTIONS[complexity], all in ONE message;
  everything else is assumed and the answer says so in one line. A
  question that can be answered on a sensible assumption is answered now;
- never a second round: if Wi asked recently and this message answers
  (the model judges, seeing Wi's questions), nothing is asked. A new
  message that doesn't answer them is a new question (live, a restated
  request 40 minutes later was taken as the answer, 2026-12-04);
- a possible emergency is never held up: it is answered at once, and the
  first two questions follow the answer.

Any failure means no questions: the answer goes ahead as before.
"""
import json
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import BaseMessage, ToolMessage

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.answers.clarify.in_answer")

CLARIFY_ARTIFACT_KIND = "clarify"
USER_TURNS = 3
MAX_OUTPUT_TOKENS = 900
URGENT_FOLLOW_UPS = 2
MAX_MISSING = 6

# How big the request is -> at most how many questions, in the one message.
MAX_QUESTIONS = {"instant": 0, "simple": 1, "multi_step": 3, "goal": 3}
COMPLEXITIES = tuple(MAX_QUESTIONS)
COSTS = ("low", "medium", "high")

QUESTIONS_INTRO = "To get this right for you, a few quick questions:"
QUESTIONS_OUTRO = "Answer whatever you can, or tap Just suggest - anything you skip, I'll assume and tell you."

_PROMPT = """You help a personal assistant, Wi, decide what to ask before answering a user's question. You only READ: you never write the answer.

First understand what they are actually asking - the decision or result they need. Then work out which facts would change THAT answer. Think like a good human expert: ask only what you really need, and never ask what you can see or reasonably infer.

Return JSON:
- "kind": a short generic name for the kind of question ("tax on investments", "family trip", "child's fever") - never names, places, amounts or personal details.
- "complexity":
  "instant" - a simple fact or quick tip;
  "simple" - one small answer for them;
  "multi_step" - a plan, a comparison or a real decision, done once;
  "goal" - something they will work on over weeks or months (lose weight, prepare for interviews, find a job, build a team).
- "urgent": true when it could be an emergency that needs action now - sudden or severe symptoms (chest pain, trouble breathing, fainting, sudden confusion), a bad fall, a person or pet that swallowed something possibly harmful (a coin, medicine, chemicals, grapes, chocolate, lilies), a serious injury, or someone talking about harming themselves. When in doubt about health or safety, true.
- "known": facts the answer depends on that are ALREADY given, each {{"fact": short_snake_case, "quote": the exact words that state it, copied character for character, "source": "user" or "profile"}}. "user" = their own messages; "profile" = what Wi knows about them. Where they live and their time zone are in the profile: they give the country (and its rules, currency and seasons) - quote them and never ask. Partly stated counts: "my dog" gives the pet. Never count something only Wi said.
- "missing": the facts NOT known that would change the answer, most important first, at most 6, each:
  {{"fact": short_snake_case,
    "changes_answer": one short line on how the answer differs depending on it ("" if it doesn't really change it - then leave it out),
    "cost_if_wrong": what happens if Wi guesses it wrong -
       "high": the answer would be wrong, unsafe or wasted (the destination of a trip they haven't named, a child's age for a dose, which exam they are preparing for);
       "medium": noticeably less useful but still right in the main;
       "low": a sensible assumption gives a mostly right answer they can easily correct (amounts for an estimate, exact dates for general advice),
    "ask": a short plain question for that one fact, with 2-3 typical options in brackets when natural ("How old is your child (under 2, 2-5, older)?"); never "What about ...?", never contact details,
    "assume": what to assume if they skip it - from what is known where you can}}
  Leave out anything already known or inferable, and anything that only adds polish.
- "answers_wis_questions": true if Wi asked the user questions recently (shown below) and their latest message replies to them - gives any of the facts asked for, or says to go ahead without them ("just suggest", "skip", "you decide"). false if Wi asked nothing, or the message is a new request, or repeats or rephrases the request without answering."""

_MISSING_ITEM: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": ["fact", "changes_answer", "cost_if_wrong", "ask", "assume"],
    "properties": {"fact": {"type": "string"}, "changes_answer": {"type": "string"},
                   "cost_if_wrong": {"type": "string", "enum": list(COSTS)},
                   "ask": {"type": "string"}, "assume": {"type": "string"}},
}

RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "clarify_in_answer",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "complexity", "urgent", "answers_wis_questions", "known", "missing"],
            "properties": {
                "kind": {"type": "string"},
                "complexity": {"type": "string", "enum": list(COMPLEXITIES)},
                "urgent": {"type": "boolean"},
                "answers_wis_questions": {"type": "boolean"},
                "known": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["fact", "quote", "source"],
                    "properties": {"fact": {"type": "string"}, "quote": {"type": "string"},
                                   "source": {"type": "string", "enum": ["user", "profile"]}},
                }},
                "missing": {"type": "array", "items": _MISSING_ITEM},
            },
        },
    },
}


@dataclass(frozen=True)
class Question:
    key: str
    ask: str
    assume: str
    cost: str = "high"                 # of guessing it wrong: low | medium | high


@dataclass(frozen=True)
class Check:
    topic: str                                       # the kind of question, a generic label
    complexity: str
    urgent: bool = False
    known: tuple[tuple[str, str], ...] = ()          # (fact, verified quote)
    ask: tuple[Question, ...] = ()                   # sent now, in one message
    assumed: tuple[Question, ...] = ()               # not known and not asked: assumed in the answer
    follow_ups: tuple[Question, ...] = ()            # urgent: asked after the answer
    asked_before: bool = False

    def questions_message(self) -> str:
        lines = [f"{i}. {q.ask}" for i, q in enumerate(self.ask, 1)] if len(self.ask) > 1 else [self.ask[0].ask]
        return "\n".join([QUESTIONS_INTRO, *lines, "", QUESTIONS_OUTRO])

    def details_note(self) -> str:
        """For the answer: what is known, what to assume (and say so), and
        whether it may be an emergency."""
        parts = []
        if self.urgent:
            parts.append("possible emergency")
        if self.known:
            parts.append("details they gave: " + "; ".join(f"{k}: {v}" for k, v in self.known))
        if self.assumed:
            parts.append("not given - assume and say so in one line: "
                         + "; ".join(f"{q.key}: {q.assume}" for q in self.assumed))
        return "[" + " | ".join(parts) + "]" if parts else ""

    def follow_up_text(self) -> str:
        if not self.follow_ups:
            return ""
        return "To help further: " + " ".join(q.ask for q in self.follow_ups)

    def record(self) -> dict[str, Any]:
        """Log fields: a generic label and counts only, never the user's words."""
        return {
            "kind": self.topic, "complexity": self.complexity, "urgent": self.urgent,
            "asked": len(self.ask), "assumed": len(self.assumed), "known": len(self.known),
            "asked_before": self.asked_before,
        }


def enabled_for(from_number: str) -> bool:
    """CLARIFY_IN_ANSWER: "off", "demo" (demo numbers) or "all"."""
    mode = get_settings().agent.clarify_in_answer.strip().lower()
    return mode == "all" or (mode == "demo" and get_data_access_settings().feature_flags.is_demo_phone(from_number))


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().strip(".,!?;:\"'").lower()


def quoted_in(quote: str, corpus: str) -> bool:
    """The quote really appears in the text (case and spacing aside)."""
    q = _normalize(quote)
    return len(q) >= 2 and q in _normalize(corpus)


LOOK_BACK_TURNS = 3


def previous_questions(messages: Sequence[BaseMessage]) -> tuple[str, str] | None:
    """(kind, the questions' text) of the questions Wi asked most recently in
    the last LOOK_BACK_TURNS turns before this one - so answers that come
    after another message in between still count (the model then judges
    whether this message answers them)."""
    starts = memory_context.turn_starts(messages)
    for back in range(2, min(LOOK_BACK_TURNS + 1, len(starts)) + 1):
        for message in messages[starts[-back]:starts[-back + 1]]:
            artifact = getattr(message, "artifact", None) if isinstance(message, ToolMessage) else None
            if isinstance(artifact, dict) and artifact.get("kind") == CLARIFY_ARTIFACT_KIND and artifact.get("topic"):
                return str(artifact["topic"]), str(artifact.get("text") or "")
    return None


def previous_clarify_topic(messages: Sequence[BaseMessage]) -> str | None:
    asked = previous_questions(messages)
    return asked[0] if asked else None


def asked_this_turn(messages: Sequence[BaseMessage]) -> bool:
    """get_answer already returned questions in this turn (since the user's
    latest message) - the agent called it a second time. Live, both sets of
    questions went out (2026-12-04)."""
    starts = memory_context.turn_starts(messages)
    for message in messages[starts[-1] if starts else 0:]:
        artifact = getattr(message, "artifact", None) if isinstance(message, ToolMessage) else None
        if isinstance(artifact, dict) and artifact.get("kind") == CLARIFY_ARTIFACT_KIND:
            return True
    return False


def _missing(data: dict[str, Any], known: dict[str, str]) -> tuple[Question, ...]:
    found: list[Question] = []
    for item in (data.get("missing") or [])[:MAX_MISSING]:
        if not isinstance(item, dict):
            continue
        key, ask = str(item.get("fact") or "").strip()[:40], str(item.get("ask") or "").strip()
        if not key or key in known or not ask or ask.lower().startswith("what about"):
            continue
        if not str(item.get("changes_answer") or "").strip():
            continue                                   # doesn't change the answer: never asked, never assumed aloud
        cost = str(item.get("cost_if_wrong")) if item.get("cost_if_wrong") in COSTS else "low"
        found.append(Question(key, ask, str(item.get("assume") or "something sensible").strip(), cost))
    return tuple(found)


def parse(raw: str, user_text: str, profile_text: str, asked_topic: str | None = None) -> Check:
    """The model's reading, with code deciding what to ask. `asked_topic`:
    Wi asked questions recently (their label), so a reply ends the asking."""
    data = json.loads(raw)
    kind = re.sub(r"\s+", " ", str(data.get("kind") or "")).strip()[:40] or "question"
    complexity = data.get("complexity") if data.get("complexity") in MAX_QUESTIONS else "multi_step"
    urgent = data.get("urgent") is True

    known: dict[str, str] = {}
    for item in data.get("known") or []:
        if not isinstance(item, dict):
            continue
        fact, quote = str(item.get("fact") or "").strip()[:40], str(item.get("quote") or "")
        corpus = user_text if item.get("source") == "user" else profile_text
        if fact and quote and quoted_in(quote, corpus):
            known.setdefault(fact, quote.strip())

    missing = _missing(data, known)
    # Only an actual reply to Wi's questions ends the asking (see the module docstring).
    asked_before = asked_topic is not None and data.get("answers_wis_questions") is True
    base = Check(kind, complexity, urgent, tuple(known.items()), asked_before=asked_before)
    if asked_before or MAX_QUESTIONS[complexity] == 0:
        return _replace(base, assumed=missing)
    if urgent:
        return _replace(base, assumed=missing, follow_ups=missing[:URGENT_FOLLOW_UPS])
    # Ask only what is costly to guess; answer the rest on stated assumptions.
    ask = tuple(q for q in missing if q.cost == "high")[:MAX_QUESTIONS[complexity]]
    return _replace(base, ask=ask, assumed=tuple(q for q in missing if q not in ask))


def answered(check: Check) -> Check:
    """The user just answered these questions (an open item said so): ask
    nothing more, assume what's still missing."""
    return _replace(check, ask=(), assumed=(*check.ask, *check.assumed), asked_before=True)


def _replace(check: Check, **changes: Any) -> Check:
    return Check(**{**check.__dict__, **changes})


async def check(question: str, details: str, state: dict[str, Any], *, user_id: uuid.UUID) -> Check | None:
    """None on any failure: then nothing is asked."""
    messages = state.get("messages") or []
    users = memory_context.recent_exchanges(messages, USER_TURNS, users_only=True)
    user_text = "\n".join(e.text for e in users)
    profile_text = "\n".join(str(state.get(key) or "") for key in ("profile", "about_user"))
    asked = previous_questions(messages)
    prompt = (
        f"What Wi knows about the user: {profile_text.strip() or 'nothing'}\n"
        f"The user's recent messages, oldest first:\n{user_text or '(none)'}\n"
        f"Questions Wi asked recently: {asked[1] if asked else '(none)'}\n"
        f"The question to answer: {question}\n"
        f"Details the assistant passed: {details or 'none'}"
    )
    try:
        client = fast_client(LLMUsage(Feature.AGENT_RESEARCH, user_id))
        raw = await acomplete(client, _PROMPT.format(), prompt, MAX_OUTPUT_TOKENS,
                              RESPONSE_FORMAT, 0.0)
        result = parse(raw, user_text, profile_text, asked[0] if asked else None)
    except Exception:
        logger.warning("clarify in answer failed, answering without questions", exc_info=True)
        return None
    logger.info("clarify in answer", extra=result.record())
    return result
