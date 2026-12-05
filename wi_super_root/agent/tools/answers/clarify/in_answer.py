"""Clarification inside get_answer: before answering an important question,
ask the user once for what would change the answer, and assume the rest.

It runs only from get_answer (agent/tools/answers/get_answer_tool.py), so
preferences, small talk, facts and actions (email, calendar, reminders,
food - they have their own drafts and confirmations) are never asked
about here. It runs before any criticality score (get_answer scores the
complete question afterwards); a simple fact ("instant") asks nothing.

One fast-model call READS the question and returns:
    topic       one of agent/tools/answers/clarify/topics.py, or "other"
    complexity  instant | simple | multi_step | goal
    urgent      a possible emergency
    known       the topic's details already stated, each with the exact
                words it is known from
    other_*     for "other" only: a short generic label and up to 3
                questions with what to assume

Code then decides, so the rules hold whatever the model says:
- a detail is known only if its quote really appears in the user's own
  messages or in what Wi knows about them;
- questions = the topic's questions (people wrote them, topics.py) minus
  what is known, at most MAX_QUESTIONS[complexity], all in ONE message
  ending "answer what you can - anything you skip, I'll assume and tell
  you";
- never a second round: if Wi's previous turn asked about the same topic
  and this message answers it (the model judges, seeing Wi's questions),
  nothing is asked - the answer goes ahead and says what it assumed. A new
  message on the same topic that doesn't answer them is asked again (live,
  a restated request 40 minutes later was taken as the answer and got a
  plan built only on assumptions, 2026-12-04);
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
from wi_super_root.agent.tools.answers.clarify import topics
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.answers.clarify.in_answer")

CLARIFY_ARTIFACT_KIND = "clarify"
USER_TURNS = 3
MAX_OUTPUT_TOKENS = 700
URGENT_FOLLOW_UPS = 2

QUESTIONS_INTRO = "To get this right for you, a few quick questions:"
QUESTIONS_OUTRO = "Answer whatever you can, or tap Just suggest - anything you skip, I'll assume and tell you."

_PROMPT = """You help a personal assistant, Wi, decide what to ask before answering a user's question. You only READ: you never write the answer.

Topics (pick exactly one; each lists the details that decide its answer):
{catalog}

Return JSON:
- "topic": the topic key that fits best, or "other".
- "complexity":
  "instant" - a simple fact or quick tip;
  "simple" - one small answer for them;
  "multi_step" - a plan, a comparison or a real decision, done once;
  "goal" - something they will work on over weeks or months (lose weight, prepare for interviews, find a job, build a team).
- "urgent": true when it could be an emergency that needs action now - sudden or severe symptoms (chest pain, trouble breathing, fainting, sudden confusion), a bad fall, a person or pet that swallowed something possibly harmful (a coin, medicine, chemicals, grapes, chocolate, lilies), a serious injury, or someone talking about harming themselves. When in doubt about health or safety, true.
- "known": for the chosen topic, each of its details that the user has ALREADY given, as {{"key": the detail's key, "quote": the exact words that state it, copied character for character, "source": "user" or "profile"}}. "user" = their own messages; "profile" = what Wi knows about them. A detail counts as given even when only partly stated - quote the part that states it: "my dog" gives the pet, "grabbed a handful of grapes" gives what's happening, "Lives in Pune" gives where they travel from. Never guess, and never count something only Wi said. Leave a detail out only if nothing states it.
- "answers_wis_questions": true if Wi asked the user questions recently (shown below) and their latest message replies to them - gives any of the details asked for, or says to go ahead without them ("just suggest", "skip", "you decide"). false if Wi asked nothing, or the message is a new request, or repeats or rephrases the request without answering.
- "other_label": for "other" only, a short generic name for the kind of question ("wedding planning", "visa application") - never names, places or personal details. "" otherwise.
- "other_questions": for "other" only, up to 3 details that would change the answer and aren't known, each {{"key": short_snake_case, "ask": a short plain question asking for one fact (never "What about ...?", never contact details), "assume": what to assume if they skip it}}. [] otherwise."""

RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "clarify_in_answer",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["topic", "complexity", "urgent", "answers_wis_questions", "known", "other_label",
                         "other_questions"],
            "properties": {
                "topic": {"type": "string", "enum": list(topics.KEYS)},
                "complexity": {"type": "string", "enum": list(topics.COMPLEXITIES)},
                "urgent": {"type": "boolean"},
                "answers_wis_questions": {"type": "boolean"},
                "known": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["key", "quote", "source"],
                    "properties": {"key": {"type": "string"}, "quote": {"type": "string"},
                                   "source": {"type": "string", "enum": ["user", "profile"]}},
                }},
                "other_label": {"type": "string"},
                "other_questions": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["key", "ask", "assume"],
                    "properties": {"key": {"type": "string"}, "ask": {"type": "string"}, "assume": {"type": "string"}},
                }},
            },
        },
    },
}


@dataclass(frozen=True)
class Check:
    topic: str
    complexity: str
    urgent: bool = False
    known: tuple[tuple[str, str], ...] = ()          # (key, verified quote)
    ask: tuple[topics.Question, ...] = ()            # sent now, in one message
    assumed: tuple[topics.Question, ...] = ()        # not known and not asked: assumed in the answer
    follow_ups: tuple[topics.Question, ...] = ()     # urgent: asked after the answer
    asked_before: bool = False
    other_label: str = ""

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
        """Log fields: names and counts only, never the user's words."""
        return {
            "topic": self.topic, "complexity": self.complexity, "urgent": self.urgent,
            "asked": len(self.ask), "assumed": len(self.assumed), "known": [k for k, _ in self.known],
            "asked_before": self.asked_before, "other_label": self.other_label,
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
    """(topic, the questions' text) of the questions Wi asked most recently in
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


def _other_questions(data: dict[str, Any]) -> tuple[topics.Question, ...]:
    found = []
    for item in (data.get("other_questions") or [])[:topics.MAX_OTHER_QUESTIONS]:
        if not isinstance(item, dict):
            continue
        key, ask = str(item.get("key") or "").strip(), str(item.get("ask") or "").strip()
        if key and ask and not ask.lower().startswith("what about"):
            found.append(topics.Question(key, ask, str(item.get("assume") or "something sensible").strip()))
    return tuple(found)


def parse(raw: str, user_text: str, profile_text: str, asked_topic: str | None = None) -> Check:
    """The model's reading, with code deciding what to ask."""
    data = json.loads(raw)
    topic = data.get("topic") if data.get("topic") in topics.KEYS else topics.OTHER
    complexity = data.get("complexity") if data.get("complexity") in topics.MAX_QUESTIONS else "multi_step"
    urgent = data.get("urgent") is True
    candidates = topics.BY_KEY[topic].questions if topic in topics.BY_KEY else _other_questions(data)
    keys = {q.key for q in candidates}

    known: dict[str, str] = {}
    for item in data.get("known") or []:
        if not isinstance(item, dict) or item.get("key") not in keys:
            continue
        quote = str(item.get("quote") or "")
        corpus = user_text if item.get("source") == "user" else profile_text
        if quote and quoted_in(quote, corpus):
            known.setdefault(str(item["key"]), quote.strip())

    missing = tuple(q for q in candidates if q.key not in known)
    # Only an actual reply to Wi's questions ends the asking (see the module docstring).
    asked_before = asked_topic is not None and asked_topic == topic and data.get("answers_wis_questions") is True
    limit = topics.MAX_QUESTIONS[complexity]
    base = Check(topic, complexity, urgent, tuple(known.items()), asked_before=asked_before,
                 other_label=str(data.get("other_label") or "").strip()[:40] if topic == topics.OTHER else "")
    if asked_before or limit == 0:
        return _replace(base, assumed=missing)
    if urgent:
        return _replace(base, assumed=missing, follow_ups=missing[:URGENT_FOLLOW_UPS])
    return _replace(base, ask=missing[:limit], assumed=missing[limit:])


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
        raw = await acomplete(client, _PROMPT.format(catalog=topics.catalog()), prompt, MAX_OUTPUT_TOKENS,
                              RESPONSE_FORMAT, 0.0)
        result = parse(raw, user_text, profile_text, asked[0] if asked else None)
    except Exception:
        logger.warning("clarify in answer failed, answering without questions", exc_info=True)
        return None
    logger.info("clarify in answer", extra=result.record())
    return result
