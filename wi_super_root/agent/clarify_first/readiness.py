"""Is the user's message ready to answer, or does Wi need to ask first?

One structured fast-model call reads the message, the user's recent
messages and what Wi knows about them, and returns:

    kind     request | situation | action | fact | chat
    urgent   a possible emergency (health, safety, a pet that swallowed
             something): never ask first
    action   for an action, which one: reminder | email | calendar |
             food_order | other
    factors  (requests, situations and actions) what would change the
             answer, each with
             slot       - for an action, which required detail it is
             blocking   - without it the answer would be wrong or useless
             source     - "user" / "profile" when it is known, else null
             quote      - the exact words it is known from
             question   - how to ask for it, when it isn't known

Code, not the model, then decides:

- A factor counts as known only if its quote really appears in the user's
  messages (or the profile text). A value the model "remembers" but can't
  quote is treated as missing, so an invented detail can't slip through.
- Ready = no blocking factor is missing. Then 0 questions are asked.
- Urgent = always ready: a possible emergency is answered at once, with
  what to do right now (router.py tells the agent), never held up by a
  question (live, "my dog grabbed a handful of grapes" got "What do you
  want to do about the grapes?").
- A situation ("my dad keeps asking what day it is") is a request for
  help with it: the situation itself is never a missing detail.
- For the common actions, what can block is fixed here, in code
  (REQUIRED): a reminder needs what and when, an email who to and what to
  say, an event what and when, a food order what to order. Anything else
  the model calls blocking is assumed instead (live, it asked for a
  "veterinarian contact").
- A blocking factor without a real question is assumed, never asked with
  a made-up one (live: "What about health concern?").
- Otherwise ask only for the missing blocking factors (at most
  MAX_QUESTIONS). Non-blocking unknowns become stated assumptions.
- Requests (advice, plans) and actions (email, calendar, reminders, food
  orders) are checked the same way, in this one place, so Wi asks
  consistently before doing anything. For actions it never asks for what
  it can look up itself or will show for confirmation anyway; the tools
  still validate what they execute, as a safety net.
- Simple facts and small talk are always ready.

Any failure is "ready": the turn then runs exactly as it did before.
"""
import asyncio
import json
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory import context as memory_context
from wi_super_root.agent.memory.context import Exchange

logger = logging.getLogger("wi_super_root.agent.clarify_first.readiness")

MAX_QUESTIONS = 3
MAX_FACTORS = 5
KINDS = ("request", "situation", "action", "fact", "chat")
ACTIONS = ("reminder", "email", "calendar", "food_order", "other")
SLOTS = ("what", "when", "recipient", "message", "other")
# The only details that can block these actions. An action not listed
# ("other": a reply to an invite, deleting an event, ...) keeps the
# model's judgment.
REQUIRED: dict[str, frozenset[str]] = {
    "reminder": frozenset({"what", "when"}),
    "email": frozenset({"recipient", "message"}),
    "calendar": frozenset({"what", "when"}),
    "food_order": frozenset({"what"}),
}

_PROMPT = """You decide whether a personal assistant has what it needs to give THIS user a good answer to their latest message, or must ask first. Return JSON only:

{"kind": "request" | "situation" | "action" | "fact" | "chat",
 "urgent": false,
 "action": "reminder" | "email" | "calendar" | "food_order" | "other",
 "factors": [{"name": "...", "slot": "what" | "when" | "recipient" | "message" | "other", "blocking": true, "why": "...", "source": "user" | "profile" | null, "quote": "..." | null, "question": "..." | null, "user_location": false}]}

kind:
- "action": asks the assistant to do something with their email, calendar, reminders, food orders or accounts.
- "fact": a simple factual or news question with one right answer, the same for everyone.
- "chat": greetings, thanks, small talk.
- "situation": they describe something happening to them, someone close to them or their pet, without asking anything ("every time I stand up the room goes black", "my dad keeps asking what day it is", "my dog grabbed some grapes"). They want help with it: what it could mean and what to do.
- "request": advice, a recommendation, a plan, a how-to, a comparison or a decision.
For fact and chat return "factors": [].

urgent: true when it could be an emergency that needs action now - sudden or severe symptoms (chest pain, trouble breathing, fainting or the room going black, sudden confusion or memory loss, a bad fall, heavy bleeding, a seizure), a person or a pet that swallowed or ate something possibly harmful (a coin, medicine, chemicals, grapes, chocolate, lilies), a serious injury, or someone talking about harming themselves. Otherwise false. When in doubt about a person's or a pet's health or safety, true.

action: for an action, which one - "reminder", "email" (write, send or reply), "calendar" (create or move an event), "food_order", or "other" for anything else. For other kinds, "other".

For a request, a situation or an action, list only the factors that would change the answer or the action (at most 5):
- For a situation, the situation itself is never a factor: they have said what is happening. Never list "the concern", "the problem", "the issue", "what you want" or "what to do about it" - a factor is always one specific fact (an age, an amount, since when, a destination). When someone describes a symptom or a pet's problem, usually nothing is blocking: the answer says what to do and which signs to watch for.
- This applies to situations only. A request still lists the facts that decide its answer, as before (health insurance: who is covered, their ages, the budget; a school: the child's age or grade; a car: the budget).
- "slot": for an action, which detail it is - "what" (what to be reminded of, what the event is, what food to order), "when", "recipient" (who an email is to), "message" (what an email should say), or "other" for anything else. For a request or a situation, "other".
- For an action only these can be blocking: a reminder - what and when; an email - who to and what to say; a calendar event - what and when; a food order - what to order. Cuisine, restaurant, length, title and wording are never blocking.
- "blocking": true only if, without it, the answer would be wrong or useless for them, or the action can't be done right (e.g. for a trip: where they start from, budget, how many people; for a reminder: when; for an email: who to and what to say). false if a sensible assumption works (e.g. a trip's vibe, a meeting's length). Preferences, tastes, styles, brands, extra features and "anything else?" are NEVER blocking - assume them and say so. If the message already gives what decides the answer (where, budget, who, when), it is ready even if more could be asked.
- Never ask for anyone's phone number, email address or contact details - not a doctor's, a vet's, a shop's or a friend's. Never ask whether they have already called someone or what they have tried so far. A reminder needs only what and when.
- A question asks for one fact, in plain words ("How old is your dog?", "When should I remind you?"), never "What about ...?".
- Never list what the assistant can look up itself: people's email addresses or contact details (it finds "Priya" or "my landlord" in their email and contacts), their emails, events and reminders (e.g. "reply to Ravi's email" - it finds the email). Never list what it will show them for confirmation anyway (the exact wording of a drafted email).
- A quote must be the words that state that one detail (e.g. "tomorrow at 9am", "around 20k each"), never the whole request.
- If the user's messages state it: "source": "user" and "quote": their exact words, copied character for character. Only lines starting "User:" or their latest message count - Wi's lines show what Wi asked or said, never a detail the user gave.
- Else if "Known about the user" states it: "source": "profile" and "quote": the exact words from there.
- Otherwise "source": null, "quote": null, and "question": a short, friendly question (under 12 words) asking for it.
- "user_location": true for EVERY factor that asks where the user lives, is based or is now - their area, city, neighbourhood or locality (e.g. for nearby doctors, schools, restaurants, services) - and false for a destination or a place they ask about. Ask for it as their area and city, never a street or house number.
Never guess or infer a value that isn't written. If the message already has everything that matters, every factor has a quote."""


# Strict structured output: every field is required, so the model can't
# leave one out (live, it sometimes dropped "user_location", and a
# location answer then wasn't saved).
_NULLABLE_STRING = {"type": ["string", "null"]}
RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "readiness",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["kind", "urgent", "action", "factors"],
            "properties": {
                "kind": {"type": "string", "enum": list(KINDS)},
                "urgent": {"type": "boolean"},
                "action": {"type": "string", "enum": list(ACTIONS)},
                "factors": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["name", "slot", "blocking", "why", "source", "quote", "question", "user_location"],
                        "properties": {
                            "name": {"type": "string"},
                            "slot": {"type": "string", "enum": list(SLOTS)},
                            "blocking": {"type": "boolean"},
                            "why": {"type": "string"},
                            "source": {"type": ["string", "null"], "enum": ["user", "profile", None]},
                            "quote": _NULLABLE_STRING,
                            "question": _NULLABLE_STRING,
                            "user_location": {"type": "boolean"},
                        },
                    },
                },
            },
        },
    },
}


@dataclass(frozen=True)
class Factor:
    name: str
    blocking: bool
    question: str
    known: bool          # its quote was found in the user's messages or profile
    value: str = ""      # the verified quote
    user_location: bool = False   # where the user lives or is (saved when they answer)


@dataclass(frozen=True)
class Readiness:
    kind: str
    factors: tuple[Factor, ...] = field(default_factory=tuple)
    urgent: bool = False

    @property
    def missing(self) -> list[Factor]:
        """The blocking factors still unknown, the ones to ask about. None
        for a possible emergency: that is answered at once."""
        if self.urgent:
            return []
        return [f for f in self.factors if f.blocking and not f.known and f.question][:MAX_QUESTIONS]

    @property
    def ready(self) -> bool:
        return not self.missing

    @property
    def asks_location(self) -> bool:
        return any(f.user_location for f in self.missing)

    def known_details(self) -> str:
        return "; ".join(f"{f.name}: {f.value}" for f in self.factors if f.known)

    def assumptions(self) -> list[str]:
        return [f.name for f in self.factors if not f.known]


READY = Readiness("unknown")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().strip(".,!?;:\"'").lower()


def quoted_in(quote: str, corpus: str) -> bool:
    """The quote really appears in the text (case and spacing aside)."""
    q = _normalize(quote)
    return len(q) >= 2 and q in _normalize(corpus)


def _whole_request(quote: str, message: str) -> bool:
    """A "quote" that is just the user's whole request proves no detail:
    "send an email to my landlord" doesn't say what the email should say."""
    q, m = _normalize(quote), _normalize(message)
    return bool(m) and len(q.split()) > 4 and len(q) >= 0.8 * len(m)


def parse(raw: str, user_text: str, profile: str, message: str = "") -> Readiness:
    """The model's JSON, with every claimed value checked against the text."""
    data = json.loads(raw)
    kind = data.get("kind") if data.get("kind") in KINDS else "request"
    urgent = data.get("urgent") is True
    if kind not in ("request", "situation", "action"):
        return Readiness(kind, urgent=urgent)
    # For a common action only its required details can block (REQUIRED).
    required = REQUIRED.get(str(data.get("action"))) if kind == "action" else None
    factors = []
    for item in (data.get("factors") or [])[:MAX_FACTORS]:
        if not isinstance(item, dict) or not str(item.get("name") or "").strip():
            continue
        quote = str(item.get("quote") or "")
        source = item.get("source")
        corpus = user_text if source == "user" else profile if source == "profile" else ""
        known = bool(quote) and quoted_in(quote, corpus) and not (source == "user" and _whole_request(quote, message))
        blocking = item.get("blocking") is True and (required is None or item.get("slot") in required)
        factors.append(Factor(
            name=str(item["name"]).strip(),
            blocking=blocking,
            # No real question -> it is assumed, never asked with a made-up one.
            question=str(item.get("question") or "").strip(),
            known=known,
            value=quote.strip() if known else "",
            user_location=item.get("user_location") is True,
        ))
    return Readiness(kind, tuple(factors), urgent=urgent)


async def check(message: str, earlier: Sequence[Exchange], profile: str, *, user_id: uuid.UUID) -> Readiness:
    """`earlier`: the last turns, the user's and Wi's words
    (agent/memory/context.py), so it knows what Wi just asked. Only the
    user's own words count as proof of a detail: quotes are checked against
    them, never against Wi's."""
    user_text = "\n".join([*(e.text for e in earlier if e.role == "user"), message])
    prompt = (
        f"Known about the user: {profile or 'nothing'}\n"
        f"The conversation so far (oldest first):\n{memory_context.as_text(earlier) or '(none)'}\n"
        f"Their latest message: {message}"
    )
    try:
        client = fast_client(LLMUsage(Feature.AGENT_RESEARCH, user_id))
        raw = await acomplete(client, _PROMPT, prompt, 800, RESPONSE_FORMAT, 0.0)
        return parse(raw, user_text, profile, message)
    except Exception:
        logger.warning("readiness check failed, answering as before", exc_info=True)
        return READY


def questions_message(missing: Sequence[Factor]) -> str:
    """What Wi sends: only the missing blocking factors' questions."""
    if len(missing) == 1:
        body = missing[0].question
    else:
        body = "\n".join(f"{i}. {f.question}" for i, f in enumerate(missing, 1))
    return f"To get this right for you:\n{body}\n\nReply with your answers, or \"just suggest\" and I'll go ahead."


def record(readiness: Readiness, route: str) -> dict[str, Any]:
    """Log fields: factor names only, never the user's words."""
    return {
        "route": route, "kind": readiness.kind, "urgent": readiness.urgent,
        "missing": [f.name for f in readiness.missing],
        "known": [f.name for f in readiness.factors if f.known],
    }
