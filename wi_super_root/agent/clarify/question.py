"""Clarification inside get_answer: understand the question first, then ask
only for what would change the answer AND is costly to guess - once - and
assume (and say) the rest.

It runs only from get_answer (agent/tools/answers/get_answer_tool.py), so
preferences, small talk, facts and actions (email, calendar, reminders -
they have their own drafts and confirmations) are never asked
about here. It runs before any criticality score (get_answer scores the
complete question afterwards).

One fast-model call UNDERSTANDS this question (no fixed list of questions
per topic - each question decides its own) and returns:
    canonical_question  the complete standalone question for later steps
    relation            new | follow_up | clarification_answer
    intent              the result needed (fact, decision, plan, and so on)
    kind        a short generic label ("tax on investments") - for logs
    complexity  instant | simple | multi_step | goal
    urgent      a possible emergency
    known       facts already given, each with the exact words it is
                known from (their messages, or what Wi knows about them:
                where they live and their time zone count - Wi never asks
                for the country it can see)
    missing     facts not known, each labelled: changes_answer (no, detail,
                flips) and cost_if_wrong (low, medium, high), with the
                question, 2-3 likely answers and what to assume

Code then decides, so the rules hold whatever the model says:
- a fact is known only if its quote really appears in the user's own
  messages or in what Wi knows about them;
- each missing fact gets a priority, CHANGES x COST (0-9). Asked: only
  those at ASK_FROM or above - the answer flips on it and a wrong guess
  costs at least medium - highest first, at most MAX_QUESTIONS[complexity]
  (10, whatever its size - owner, 2026-12-29: "max 10, don't limit it to
  simple question, plan or goal"; a plain fact asks nothing), all in ONE
  message, each
  with its likely answers. Everything else is assumed and the answer says
  so in one line: a question answerable on sensible assumptions is
  answered now;
- never a second round: if Wi asked recently and this message answers
  (the model judges, seeing Wi's questions), nothing is asked. A new
  message that doesn't answer them is a new question (live, a restated
  request 40 minutes later was taken as the answer, 2026-12-04);
- a possible emergency is never held up: it is answered at once, and the
  first two questions follow the answer.

A second reading, for high-stakes questions only (health, money, legal
standing, safety, a goal worked on for weeks - the first reading says so,
or a missing fact is costly to guess): models miss ambiguity they don't
look for (CLAMBER, arXiv 2405.12063), and asking for the different ways a
request could be read finds it (INTENT-SIM, arXiv 2311.09469). One more
fast call lists 1-3 readings and the facts they disagree on; with two or
more readings, those facts join the missing list as answer-flipping and
the same rules above decide what is asked. Its failure keeps the first
reading. The log and wi.agent.clarify.second_reading count what it added
and how much of it was asked - the gain per question (LHAW). Off with
AGENT_CLARIFY_SECOND_READING=false.

Any failure means no questions: the answer goes ahead as before.
"""
import json
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from langchain_core.messages import BaseMessage, ToolMessage

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_super_root import telemetry
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.clarify.question")

CLARIFY_ARTIFACT_KIND = "clarify"
HISTORY_TURNS = 10
CONTEXT_MESSAGE_CHARS = 500
HISTORY_CONTEXT_CHARS = 5000
MAX_OUTPUT_TOKENS = 1800
URGENT_FOLLOW_UPS = 2
MAX_MISSING = 12

# How big the request is -> at most how many questions, in the one message.
# Owner, 2026-12-29: at most 10 whatever the size ("don't limit it to simple
# question, plan or goal"); still only the questions that change the answer
# (ASK_FROM). A plain fact ("instant") is answered straight away.
MOST_QUESTIONS = 10
MAX_QUESTIONS = {"instant": 0, "simple": MOST_QUESTIONS, "multi_step": MOST_QUESTIONS, "goal": MOST_QUESTIONS}
COMPLEXITIES = tuple(MAX_QUESTIONS)
RELATIONS = ("new", "follow_up", "clarification_answer")
INTENTS = ("factual", "explanation", "how_to", "comparison", "decision_support", "planning", "other")
# Priority = CHANGES x COST: does the answer change with it, and what does a
# wrong guess cost. Asked from ASK_FROM: "flips" with a wrong guess costing
# at least "medium" (3 x 2). A "detail" never is (at most 1 x 3).
CHANGES = {"no": 0, "detail": 1, "flips": 3}
COST = {"low": 1, "medium": 2, "high": 3}
ASK_FROM = 6
MAX_OPTIONS = 3
# Owner, 2026-12-29: "options are truncated" - they were cut at 20 characters
# (WhatsApp's button limit, "Mentorship opportuni"). Then: "reduce the text
# instead of cut" - the model words each option short (at most 20 characters,
# fits a WhatsApp button whole). One that is still longer is kept whole up to
# OPTION_CHARS here; a WhatsApp button title drops whole words to fit
# (open_items._title), and a tap still answers with the whole option.
OPTION_CHARS = 40


def _option_text(raw: object) -> str:
    """One likely answer, whole: no brackets or " / " (the message lists them
    as "(a / b / c)"), cut at a word only when very long."""
    text = " ".join(" ".join(str(raw).split()).replace(" / ", ", ").replace("(", "").replace(")", "").split())
    if len(text) <= OPTION_CHARS:
        return text
    return text[:OPTION_CHARS].rsplit(" ", 1)[0].rstrip(",;:-")

QUESTIONS_INTRO = "To get this right for you, a few quick questions:"
QUESTIONS_OUTRO = "Answer whatever you can, or tap Just suggest - anything you skip, I'll assume and tell you."

_PROMPT = """You help a personal assistant, Wi, decide what to ask before answering a user's question. You only READ: you never write the answer.

First understand what they are actually asking - the decision or result they need. Then work out which facts would change THAT answer. Think like a good human expert: ask only what you really need, and never ask what you can see or reasonably infer.

The prompt distinguishes the user's exact words, the agent's interpretation, recent dialogue and stored user context. The user's current words have the highest priority. Use Wi's earlier words only to resolve references such as "that" or "the second option"; never treat something Wi said as a fact the user supplied. Stored context is background and loses to anything the user says now.

Return JSON:
- "canonical_question": the complete standalone question downstream steps should answer. Resolve references using the dialogue and incorporate facts the user supplied, but never invent a fact. Preserve the requested result: a follow-up such as "What about economics?" must still say what decision about economics is being considered.
- "relation": "new" for a new request, "follow_up" when it continues a prior request or decision, or "clarification_answer" when it answers questions Wi asked.
- "intent": "factual", "explanation", "how_to", "comparison", "decision_support", "planning" or "other" - the result the user needs, not merely the topic.
- "kind": a short generic name for the kind of question ("tax on investments", "family trip", "child's fever") - never names, places, amounts or personal details.
- "complexity":
  "instant" - a simple fact or quick tip;
  "simple" - one small answer for them;
  "multi_step" - a plan, a comparison or a real decision, done once;
  "goal" - something they will work on over weeks or months (lose weight, prepare for interviews, find a job, build a team).
- "urgent": true when it could be an emergency that needs action now - sudden or severe symptoms (chest pain, trouble breathing, fainting, sudden confusion), a bad fall, a person or pet that swallowed something possibly harmful (a coin, medicine, chemicals, grapes, chocolate, lilies), a serious injury, or someone talking about harming themselves. When in doubt about health or safety, true.
- "known": facts the answer depends on that are ALREADY given, each {{"fact": short_snake_case, "quote": the exact words that state it, copied character for character, "source": "user" or "profile", "says": the fact in a few plain words, as the user would say it of themselves ("vegetarian", "married", "salaried in India", "moving to Pune in March")}}. "user" = their own messages; "profile" = what Wi knows about them. Where they live and their time zone are in the profile: they give the country they live in (its currency, seasons and everyday rules) - quote them and never ask that. They do NOT show where a company is registered, which country taxes them, or which law applies to a matter elsewhere: when that could change the answer and the message doesn't say, it is missing. Partly stated counts: "my dog" gives the pet. Never count something only Wi said.
- "high_stakes": true when a wrong or misread answer could hurt their health, money, legal standing or safety, or it is a big decision or a goal they will spend weeks on.
- "missing": the facts NOT known that the answer depends on, at most 12, each:
  {{"fact": short_snake_case,
    "changes_answer": "flips" - a different answer depending on what they say (the destination of a trip they haven't named, which exam they prepare for);
                      "detail" - the same answer, with different numbers or specifics (amounts for an estimate, exact dates for general advice);
                      "no" - the same answer whatever they say,
    "cost_if_wrong": what a wrong guess costs -
                      "high": bad advice, harm to health, money or legal standing, a wrong booking (a child's age for a dose);
                      "medium": wasted effort, the plan has to be redone;
                      "low": easy to correct in the next message,
    "ask": a short plain question for that one fact, without the options; never "What about ...?", never contact details,
    "options": 2-3 likely answers, the most likely first, each as SHORT as it can be said - 1 to 3 words, at most 20 characters ("Mentorship", not "Mentorship opportunities"; "Under 5", not "Younger than five years old"): shorten the wording, never cut a word,
    "assume": what to assume if they skip it - from what is known where you can}}
  Leave out anything already known or inferable.
  Ask only for facts the user is expected to know. Do not ask the user for current facts Wi can research, such as current rules, prices, deadlines, admissions requirements or market conditions.
  A symptom the person has ("itchy scalp", "my knee hurts", "I keep getting headaches"): how long it has lasted, how bad it is and what else comes with it decide whether it needs a doctor - they flip the answer and a wrong guess costs "high"; list the ones not given. Such a question is never "instant".
- "answers_wis_questions": true if Wi asked the user questions recently (shown below) and their latest message replies to them - gives any of the facts asked for, or says to go ahead without them ("just suggest", "skip", "you decide"). false if Wi asked nothing, or the message is a new request, or repeats or rephrases the request without answering."""

_MISSING_ITEM: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": ["fact", "changes_answer", "cost_if_wrong", "ask", "options", "assume"],
    "properties": {"fact": {"type": "string"}, "changes_answer": {"type": "string", "enum": list(CHANGES)},
                   "cost_if_wrong": {"type": "string", "enum": list(COST)},
                   "ask": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}},
                   "assume": {"type": "string"}},
}

RESPONSE_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "clarify_in_answer",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["canonical_question", "relation", "intent", "kind", "complexity", "urgent", "high_stakes",
                         "answers_wis_questions", "known", "missing"],
            "properties": {
                "canonical_question": {"type": "string"},
                "relation": {"type": "string", "enum": list(RELATIONS)},
                "intent": {"type": "string", "enum": list(INTENTS)},
                "kind": {"type": "string"},
                "complexity": {"type": "string", "enum": list(COMPLEXITIES)},
                "urgent": {"type": "boolean"},
                "high_stakes": {"type": "boolean"},
                "answers_wis_questions": {"type": "boolean"},
                "known": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["fact", "quote", "source", "says"],
                    "properties": {"fact": {"type": "string"}, "quote": {"type": "string"}, "says": {"type": "string"},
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
    priority: int = 9                  # CHANGES x COST, 0-9
    options: tuple[str, ...] = ()      # likely answers, the most likely first
    cost: str = "low"                  # what a wrong guess costs: low, medium, high

    @property
    def text(self) -> str:
        """The question as sent: its likely answers after it."""
        return f"{self.ask} ({' / '.join(self.options)})" if self.options else self.ask


# What Wi used is shown by code above the answer (Check.shown_block, owner 2026-12-30),
# so the answer itself doesn't repeat it.
SHOWN_NOTE = "Wi shows the user what it knew and assumed above the answer: don't repeat it"


@dataclass(frozen=True)
class Check:
    topic: str                                       # the kind of question, a generic label
    complexity: str
    urgent: bool = False
    known: tuple[tuple[str, str], ...] = ()          # (fact, verified quote)
    from_profile: tuple[str, ...] = ()               # the known facts taken from what Wi knows about them
    says: tuple[tuple[str, str], ...] = ()           # (fact, a few plain words for it): what the user is shown
    ask: tuple[Question, ...] = ()                   # sent now, in one message
    assumed: tuple[Question, ...] = ()               # not known and not asked: assumed in the answer
    follow_ups: tuple[Question, ...] = ()            # urgent: asked after the answer
    unsure: tuple[Question, ...] = ()                # asked, and their answer didn't give it ("Not sure")
    asked_before: bool = False
    high_stakes: bool = False                        # the first reading says a misread is costly
    second_reading: str = ""                         # "" not run; added, nothing or failed
    added: tuple[str, ...] = ()                      # facts the second reading added
    canonical_question: str = ""                    # complete question for the downstream steps
    relation: str = "new"                           # new | follow_up | clarification_answer
    intent: str = "other"                           # the result the user needs

    def questions_message(self) -> str:
        lines = [f"{i}. {q.text}" for i, q in enumerate(self.ask, 1)] if len(self.ask) > 1 else [self.ask[0].text]
        return "\n".join([QUESTIONS_INTRO, *lines, "", QUESTIONS_OUTRO])

    def details_note(self) -> str:
        """For the answer: what is known, what to assume (and say so), and
        whether it may be an emergency. When nothing is asked about a real
        question (not a plain fact), the answer opens by saying why (owner,
        2026-12-29: "make user feel like we know about you"): what Wi
        already knew about them, and what it assumed."""
        parts = []
        if self.urgent:
            parts.append("possible emergency")
        given = [(k, v) for k, v in self.known if k not in self.from_profile]
        if given:
            parts.append("details they gave: " + "; ".join(f"{k}: {v}" for k, v in given))
        if self.from_profile:
            parts.append("what Wi already knows about them and used: "
                         + "; ".join(f"{k}: {v}" for k, v in self.known if k in self.from_profile))
        if self.assumed:
            parts.append("not given - assume: " + "; ".join(f"{q.key}: {q.assume}" for q in self.assumed))
        if self.shown_block():
            parts.append(SHOWN_NOTE)
        return "[" + " | ".join(parts) + "]" if parts else ""

    def shown_block(self) -> str:
        """Shown to the user above the answer (owner, 2026-12-30: when Wi uses what it
        knows or assumes, show it): what Wi knows about them, what they weren't sure
        about, and what it assumed. Built by code from this check, never written by
        the model. "" for a plain fact or when nothing was used."""
        if self.ask or self.urgent or self.complexity == "instant":   # an emergency: the steps come first
            return ""
        lines = []
        if self.known:
            # In a few words ("vegetarian"), never their sentence back (live run, 2026-12-31).
            words = dict(self.says)
            lines.append("*What I know about you:* " + "; ".join(words.get(k) or f"{_label(k)}: {v}" for k, v in self.known))
        if self.unsure:
            lines.append("*You weren't sure about:* " + "; ".join(_label(q.key) for q in self.unsure))
        if assumed := [q for q in self.assumed if q.assume.strip()]:
            lines.append("*Assuming:* " + "; ".join(q.assume.strip() for q in assumed))
        return "\n".join(lines)

    def follow_up_text(self) -> str:
        if not self.follow_ups:
            return ""
        return "To help further: " + " ".join(q.text for q in self.follow_ups)

    def record(self) -> dict[str, Any]:
        """Log fields: a generic label and counts only, never the user's words."""
        return {
            "kind": self.topic, "complexity": self.complexity, "urgent": self.urgent,
            "relation": self.relation, "intent": self.intent,
            "asked": len(self.ask), "assumed": len(self.assumed), "known": len(self.known),
            "asked_before": self.asked_before,
            "second_reading": self.second_reading or "not_run",
            "asked_from_second_reading": sum(q.key in self.added for q in self.ask),
            "priorities": sorted((q.priority for q in (*self.ask, *self.assumed)), reverse=True),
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
# Only questions asked this recently can be "answered" by this message: a
# reply comes within minutes, and questions left open longer come back as an
# open item ([Finish it] [Drop it]). Without it, questions from days ago made
# a new question ("I have an itchy scalp", 2026-12-09) count as their answer,
# so nothing was asked.
ASKED_WITHIN = timedelta(hours=2)


def previous_questions(messages: Sequence[BaseMessage]) -> tuple[str, str] | None:
    """(kind, the questions' text) of the questions Wi asked most recently in
    the last LOOK_BACK_TURNS turns before this one - so answers that come
    after another message in between still count (the model then judges
    whether this message answers them). Only turns from the last
    ASKED_WITHIN count (when the messages carry their time)."""
    starts = memory_context.turn_starts(messages)
    now = thread_messages.stamped_time(messages[starts[-1]]) if starts else None
    for back in range(2, min(LOOK_BACK_TURNS + 1, len(starts)) + 1):
        then = thread_messages.stamped_time(messages[starts[-back]])
        if now and then and now - then > ASKED_WITHIN:
            return None
        for message in messages[starts[-back]:starts[-back + 1]]:
            artifact = getattr(message, "artifact", None) if isinstance(message, ToolMessage) else None
            if isinstance(artifact, dict) and artifact.get("kind") == CLARIFY_ARTIFACT_KIND and artifact.get("topic"):
                return str(artifact["topic"]), str(artifact.get("text") or "")
    return None


def previous_request(messages: Sequence[BaseMessage]) -> tuple[str, str] | None:
    """(the question Wi's recent clarifying questions were about, those
    questions' text): what the user's reply answers. The question is the one
    get_answer was given then (kept in the questions' artifact since
    2026-12-20), else the user's own message that started that turn."""
    starts = memory_context.turn_starts(messages)
    for back in range(2, min(LOOK_BACK_TURNS + 1, len(starts)) + 1):
        turn = messages[starts[-back]:starts[-back + 1]]
        for message in turn:
            artifact = getattr(message, "artifact", None) if isinstance(message, ToolMessage) else None
            if isinstance(artifact, dict) and artifact.get("kind") == CLARIFY_ARTIFACT_KIND and artifact.get("topic"):
                asked = str(artifact.get("question") or "").strip() or memory_context.user_text(turn[0].content).strip()
                return (asked, str(artifact.get("text") or "")) if asked else None
    return None


def complete_question(original: str, questions: str, reply: str, given: str) -> str:
    """The full question after the user answered Wi's questions (owner,
    2026-12-20): live, the agent passed only "weeks, moderate, natural
    remedies" for an acne question, and Wi answered about headaches. Kept as
    given when it already carries the original question."""
    if not original or original.lower() in given.lower():
        return given
    return f"{original}\n{questions}\nTheir answers: {reply or given}".strip()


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
        changes = CHANGES.get(str(item.get("changes_answer")), 0)
        if changes == 0:
            continue                                   # the same answer whatever they say: never asked or assumed aloud
        found.append(_question(item, key, ask, changes))
    # Most important first: the highest priority, the model's order among equals.
    return tuple(sorted(found, key=lambda q: -q.priority))


def _question(item: dict[str, Any], key: str, ask: str, changes: int) -> Question:
    cost = str(item.get("cost_if_wrong")) if item.get("cost_if_wrong") in COST else "low"
    options = tuple(o for o in (_option_text(x) for x in item.get("options") or []) if o)[:MAX_OPTIONS]
    return Question(key, ask, str(item.get("assume") or "something sensible").strip(), changes * COST[cost], options, cost)


def parse(
    raw: str, user_text: str, profile_text: str, asked_topic: str | None = None, *, fallback_question: str = "",
) -> Check:
    """The model's reading, with code deciding what to ask. `asked_topic`:
    Wi asked questions recently (their label), so a reply ends the asking."""
    data = json.loads(raw)
    kind = re.sub(r"\s+", " ", str(data.get("kind") or "")).strip()[:40] or "question"
    complexity = data.get("complexity") if data.get("complexity") in MAX_QUESTIONS else "multi_step"
    urgent = data.get("urgent") is True
    canonical = re.sub(r"\s+", " ", str(data.get("canonical_question") or "")).strip()[:1500]
    canonical = canonical or fallback_question.strip()[:1500]
    relation = data.get("relation") if data.get("relation") in RELATIONS else "new"
    intent = data.get("intent") if data.get("intent") in INTENTS else "other"

    known: dict[str, str] = {}
    says: dict[str, str] = {}
    from_profile: list[str] = []
    for item in data.get("known") or []:
        if not isinstance(item, dict):
            continue
        fact, quote = str(item.get("fact") or "").strip()[:40], str(item.get("quote") or "")
        corpus = user_text if item.get("source") == "user" else profile_text
        if fact and quote and quoted_in(quote, corpus) and fact not in known:
            known[fact] = quote.strip()
            if said := str(item.get("says") or "").strip()[:80]:
                says[fact] = said
            if item.get("source") != "user":
                from_profile.append(fact)

    missing = _missing(data, known)
    # Only an actual reply to Wi's questions ends the asking (see the module docstring).
    asked_before = asked_topic is not None and data.get("answers_wis_questions") is True
    base = Check(kind, complexity, urgent, tuple(known.items()), from_profile=tuple(from_profile), says=tuple(says.items()),
                 asked_before=asked_before,
                 high_stakes=data.get("high_stakes") is True, canonical_question=canonical,
                 relation=relation, intent=intent)
    return _decide(base, missing)


def _decide(base: Check, missing: tuple[Question, ...]) -> Check:
    if base.asked_before:
        # They answered Wi's questions: what is still missing and would have been asked, they weren't sure of.
        return _replace(base, ask=(), assumed=missing, unsure=tuple(q for q in missing if q.priority >= ASK_FROM))
    if MAX_QUESTIONS[base.complexity] == 0:
        return _replace(base, ask=(), assumed=missing)
    if base.urgent:
        return _replace(base, ask=(), assumed=missing, follow_ups=missing[:URGENT_FOLLOW_UPS])
    # Ask only what flips the answer and is costly to guess; assume the rest, stated.
    ask = tuple(q for q in missing if q.priority >= ASK_FROM)[:MAX_QUESTIONS[base.complexity]]
    return _replace(base, ask=ask, assumed=tuple(q for q in missing if q not in ask))


# --- the second reading (high-stakes questions only) ------------------------------------------

MAX_READINGS = 3
MAX_ADDED = 2
SECOND_READING_TOKENS = 500

_SECOND_PROMPT = """You check how a personal assistant, Wi, understood a user's request before it answers. The stakes are high - health, money, legal standing, safety or a big decision - so a misread is costly. You only READ: you never write the answer.

List what the user could reasonably mean: 1 reading when the request is clear, 2-3 when a careful person could take it more than one way (which person, which account, which year, buy or sell, the user or someone else, a one-off or a plan). Then list the facts the readings disagree on: facts that, once known, say which reading is right. Never a fact already given in their messages or in what Wi knows about them, and never one Wi already noted as missing.

Return JSON:
- "readings": 1-3 short descriptions of what they could mean, the most likely first.
- "differ_on": at most 3 facts, empty when there is 1 reading, each
  {{"fact": short_snake_case,
    "cost_if_wrong": "high" (bad advice, harm to health, money or legal standing), "medium" (wasted effort) or "low" (easy to correct next message),
    "ask": a short plain question for that one fact, without the options,
    "options": 2-3 likely answers, the most likely first, each as SHORT as it can be said - 1 to 3 words, at most 20 characters ("Mentorship", not "Mentorship opportunities"; "Under 5", not "Younger than five years old"): shorten the wording, never cut a word,
    "assume": what to assume if they skip it - the most likely reading}}"""

_DIFFER_ITEM: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "required": ["fact", "cost_if_wrong", "ask", "options", "assume"],
    "properties": {"fact": {"type": "string"}, "cost_if_wrong": {"type": "string", "enum": list(COST)},
                   "ask": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}},
                   "assume": {"type": "string"}},
}

SECOND_READING_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "clarify_second_reading",
        "strict": True,
        "schema": {
            "type": "object", "additionalProperties": False, "required": ["readings", "differ_on"],
            "properties": {"readings": {"type": "array", "items": {"type": "string"}},
                           "differ_on": {"type": "array", "items": _DIFFER_ITEM}},
        },
    },
}


def high_stakes(check: Check) -> bool:
    """Worth a second reading: a misread is costly, and something may still
    be asked (never an emergency - it is answered at once - nor a reply to
    Wi's questions, nor an instant fact)."""
    if check.urgent or check.asked_before or MAX_QUESTIONS[check.complexity] == 0:
        return False
    return (check.high_stakes or check.complexity == "goal"
            or any(q.cost == "high" for q in (*check.ask, *check.assumed)))


def widened(first: Check, raw: str) -> Check:
    """The first reading plus the facts a second reading says the possible
    readings disagree on - only when it found two or more readings - and
    what to ask decided again by the same rules."""
    data = json.loads(raw)
    readings = [r for r in (str(x).strip() for x in data.get("readings") or []) if r][:MAX_READINGS]
    missing = (*first.ask, *first.assumed)
    seen = {k for k, _ in first.known} | {q.key for q in missing}
    seen_asks = {_normalize(q.ask) for q in missing}
    added: list[Question] = []
    for item in (data.get("differ_on") or []) if len(readings) >= 2 else []:
        if not isinstance(item, dict) or len(added) >= MAX_ADDED:
            continue
        key, ask = str(item.get("fact") or "").strip()[:40], str(item.get("ask") or "").strip()
        if not key or not ask or key in seen or _normalize(ask) in seen_asks or ask.lower().startswith("what about"):
            continue
        seen.add(key)
        added.append(_question(item, key, ask, CHANGES["flips"]))     # the readings disagree on it: it flips the answer
    if not added:
        return _replace(first, second_reading="nothing")
    merged = tuple(sorted((*missing, *added), key=lambda q: -q.priority))
    return _replace(_decide(first, merged), second_reading="added", added=tuple(q.key for q in added))


def answered(check: Check) -> Check:
    """The user just answered these questions (an open item said so): ask
    nothing more, assume what's still missing."""
    return _replace(check, ask=(), assumed=(*check.ask, *check.assumed), unsure=check.ask, asked_before=True)


def _label(key: str) -> str:
    """A fact's key as words: "filing_status" -> "filing status"."""
    return key.replace("_", " ").strip()


def _replace(check: Check, **changes: Any) -> Check:
    return Check(**{**check.__dict__, **changes})


def _judged_here(asked: tuple[str, str] | None) -> str | None:
    """Whether this message answers Wi's earlier questions is the reply
    router's call when open items are on: Wi's questions wait as an open
    item, the router reads every message against them, and an answer
    reaches get_answer as `answered` (step02_clarify). Then the model's own
    answers_wis_questions is ignored - two judges disagreed live (W-010:
    the router said "new", this said "answer", and nothing was asked). With
    open items off, this model is the only judge."""
    if asked is None or get_settings().agent.open_items_enabled:
        return None
    return asked[0]


def _prior_dialogue(messages: Sequence[BaseMessage]) -> list[memory_context.Exchange]:
    """Up to ten complete turns before the current user turn, oldest first."""
    starts = memory_context.turn_starts(messages)
    if len(starts) < 2:
        return []
    prior_starts = starts[:-1]
    first = prior_starts[-HISTORY_TURNS] if len(prior_starts) >= HISTORY_TURNS else prior_starts[0]
    return memory_context.exchanges(messages[first:starts[-1]])


def _latest_user_words(messages: Sequence[BaseMessage]) -> str:
    for exchange in reversed(memory_context.exchanges(messages)):
        if exchange.role == "user":
            return exchange.text
    return ""


def _dialogue_text(
    exchanges: Sequence[memory_context.Exchange], total_chars: int, *, keep_latest: bool,
) -> str:
    """Role-labelled dialogue with both per-message and total bounds."""
    lines = [f"{'User' if exchange.role == 'user' else 'Wi'}: {exchange.text[:CONTEXT_MESSAGE_CHARS]}"
             for exchange in exchanges]
    ordered = reversed(lines) if keep_latest else iter(lines)
    selected: list[str] = []
    used = 0
    for line in ordered:
        remaining = total_chars - used
        if remaining <= 0:
            break
        selected.append(line[:remaining])
        used += min(len(line), remaining) + 1
    if keep_latest:
        selected.reverse()
    return "\n".join(selected)


async def check(question: str, details: str, state: dict[str, Any], *, user_id: uuid.UUID) -> Check | None:
    """None on any failure: then nothing is asked."""
    messages = state.get("messages") or []
    current_words = _latest_user_words(messages) or question
    history = _prior_dialogue(messages)
    profile_text = str(state.get("about_user") or state.get("profile") or "").strip()
    asked = previous_questions(messages)
    pending = previous_request(messages) if asked else None
    user_evidence = [current_words]
    user_evidence += [exchange.text for exchange in history if exchange.role == "user"]
    if pending:
        user_evidence.append(pending[0])
    user_text = "\n".join(dict.fromkeys(text for text in user_evidence if text))
    history_text = _dialogue_text(history, HISTORY_CONTEXT_CHARS, keep_latest=True) or "(none)"
    pending_text = (f"Original request: {pending[0]}\nQuestions Wi asked: {pending[1]}" if pending else "(none)")
    prompt = (
        f"Current user's exact words:\n{current_words}\n"
        f"Agent's interpretation of the question (a hint, not user evidence):\n{question}\n"
        f"Pending clarification, if any:\n{pending_text}\n"
        f"Previous {HISTORY_TURNS} complete user-Wi turns, oldest first, within a fixed size limit:\n{history_text}\n"
        f"What Wi knows about the user (background, overridden by their words):\n{profile_text or 'nothing'}\n"
        f"Questions Wi asked recently: {asked[1] if asked else '(none)'}\n"
        f"Details the assistant passed (a hint, not user evidence): {details or 'none'}"
    )
    try:
        client = fast_client(LLMUsage(Feature.AGENT_CLARIFY, user_id))
        raw = await acomplete(client, _PROMPT.format(), prompt, MAX_OUTPUT_TOKENS,
                              RESPONSE_FORMAT, 0.0)
        result = parse(raw, user_text, profile_text, _judged_here(asked), fallback_question=question)
    except Exception:
        logger.warning("clarify in answer failed, answering without questions", exc_info=True)
        return None
    if get_settings().agent.clarify_second_reading and high_stakes(result):
        result = await second_reading(result, prompt, user_id=user_id)
    logger.info("clarify in answer", extra=result.record())
    return result


async def second_reading(first: Check, prompt: str, *, user_id: uuid.UUID) -> Check:
    """One more fast call on a high-stakes question; any failure keeps the
    first reading."""
    noted = ", ".join(q.key for q in (*first.ask, *first.assumed)) or "nothing"
    try:
        client = fast_client(LLMUsage(Feature.AGENT_CLARIFY, user_id))
        raw = await acomplete(client, _SECOND_PROMPT.format(), f"{prompt}\nFacts Wi already noted as missing: {noted}",
                              SECOND_READING_TOKENS, SECOND_READING_FORMAT, 0.0)
        result = widened(first, raw)
    except Exception:
        logger.warning("second reading failed, keeping the first", exc_info=True)
        result = _replace(first, second_reading="failed")
    telemetry.clarify_second_reading.add(1, {"outcome": result.second_reading})
    asked = sum(q.key in result.added for q in result.ask)
    if asked:
        telemetry.clarify_second_reading.add(asked, {"outcome": "asked"})
    return result
