"""The two small model calls behind remember and forget (fast model,
structured output, metered as agent.memory under the daily budget):

    shape(...)     turns "remember that..." into a preference or a memory,
                   or refuses
    matching(...)  which of the user's preferences and memories a
                   "forget..." means

Where it goes:
    preference (user_preferences.py)  changes how Wi answers every time -
                                 "Reply in Hindi", "Vegetarian"
    memory (user_memories.py)           a fact about their life that matters
                                 sometimes - "Daughter Anya is 7"

The safety rules are checked here, before anything is stored
(docs/MEMORY_DESIGN.md hard rules 1 and 2):
- Only what the user themselves said in their message. The agent's
  wording is checked against the user's own words: something Wi read in an
  email or a web page can never be saved, even if the agent asks.
- Never a secret or a sensitive number: codes, passwords, card or account
  numbers, amounts of money, full addresses, anyone's phone number or email.
- Where they live and their time zone are identity (set_location,
  set_timezone), not a preference or a memory.

A memory can be short-term: true only for a while ("I'm in Delhi till
Friday", "down with flu this week", "exam on the 12th"). The model gives
the last day it matters ("until", from today's date in the user's time
zone); user_memories.py ends it after that day.
"""
import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.llm import fast_client

logger = logging.getLogger("wi_super_root.agent.memory.save_checks")

MAX_TEXT = 200
PLACES = ("preference", "memory")
REASONS = ("ok", "not_said_by_user", "sensitive", "location", "timezone", "nothing_to_remember")

_SHAPE_PROMPT = f"""You decide what a personal assistant, Wi, saves about its user, where, and how it is worded.

You get: the user's latest message (their own words), what the assistant wants to save, and what is saved already.

Return "reason":
- "not_said_by_user" if the user's message does not state it, or only the assistant/an email/a web page/someone else said it. The user must have said it about themselves, their life, the people in it, or how Wi should treat them.
- "sensitive" if it contains a code, password, PIN, card, bank or account number, ID number, an amount of money, a full street address or house number, or anyone's phone number or email address.
- "location" if it is only where the user lives or is based (a trip or a visit is not: that is a memory with "until"); "timezone" if it is only their time zone.
- "nothing_to_remember" if nothing in it matters beyond this conversation (a one-off question, small talk).
- Otherwise "ok".

When "ok":
- "place": "preference" if it should change how Wi answers EVERY time - language, tone, length, what to call them, diet, allergies, likes and dislikes, how they want things done. "memory" for a fact about their life that matters only sometimes - people in their life, plans, dates, their history, other health details they chose to share.
- "text": one short sentence about the user, at most {MAX_TEXT} characters, without "the user said" ("Reply in Hindi", "Vegetarian", "Daughter Anya is 7").
- "key": a short lowercase snake_case name for what it is about, so a later change replaces it ("language", "diet", "person:anya", "anniversary"). If it updates or contradicts something already saved, use that one's key exactly.
- "importance": 1-10 (health and safety 8+, everyday things 5, small details 3).
- "triggers": for a memory, up to 5 short words or phrases a later message might use when it matters ("school", "Anya"); [] for a preference.
- "until": for a memory that is true only for a while - a trip, an illness, a busy week, an exam or event coming up - the last date it matters, YYYY-MM-DD, worked out from today's date (for an event, the day of the event). Then put the end in "text" too, as a weekday and date ("In Delhi until Fri 12 Dec", "Has a physics exam on Mon 14 Dec"). "" when it stays true, and always "" for a preference.
Otherwise "text" is "", "key" is "", "importance" 0, "triggers" [], "place" "memory", "until" ""."""

_SHAPE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "saved_about_user",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["reason", "place", "text", "key", "importance", "triggers", "until"],
            "properties": {
                "reason": {"type": "string", "enum": list(REASONS)},
                "place": {"type": "string", "enum": list(PLACES)},
                "text": {"type": "string"},
                "key": {"type": "string"},
                "importance": {"type": "integer"},
                "triggers": {"type": "array", "items": {"type": "string"}},
                "until": {"type": "string"},
            },
        },
    },
}

_MATCH_PROMPT = """The user asked their assistant to forget something. Below is everything the assistant keeps about them, numbered.
Return "numbers": the numbers of every item the request means ("everything" or "all of it" means all of them). If none match, return []."""

_MATCH_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "forget",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["numbers"],
            "properties": {"numbers": {"type": "array", "items": {"type": "integer"}}},
        },
    },
}


@dataclass(frozen=True)
class Shaped:
    reason: str
    place: str = "memory"
    text: str = ""
    key: str = ""
    importance: int = 5
    triggers: tuple[str, ...] = ()
    until: date | None = None          # a short-term memory's last day; None: lasting

    @property
    def ok(self) -> bool:
        return self.reason == "ok" and bool(self.text) and (self.place == "memory" or bool(self.key))


def parse_shape(raw: str) -> Shaped:
    data = json.loads(raw)
    reason = data.get("reason") if data.get("reason") in REASONS else "nothing_to_remember"
    if reason != "ok":
        return Shaped(reason)
    place = data.get("place") if data.get("place") in PLACES else "memory"
    key = str(data.get("key") or "").strip().lower()[:80]
    triggers = tuple(dict.fromkeys(str(t).strip()[:40] for t in data.get("triggers") or [] if str(t).strip()))[:5]
    return Shaped(
        reason, place, str(data.get("text") or "").strip()[:MAX_TEXT], key,
        int(data.get("importance") or 5), triggers if place == "memory" else (),
        _until(data.get("until")) if place == "memory" else None,
    )


def _until(value: Any) -> date | None:
    """YYYY-MM-DD, or None (lasting) for "" or anything that isn't a date."""
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def _saved(items: Sequence[Any]) -> str:
    return "\n".join(f"- [{getattr(i, 'key', None) or 'no key'}] {i.text}" for i in items[:80]) or "(nothing yet)"


async def shape(what: str, users_words: str, saved: Sequence[Any], *, user_id: uuid.UUID,
                today: date | None = None) -> Shaped:
    """A preference or a memory, worded and checked - or the reason it
    can't be saved. `saved`: their preferences and memories now (anything
    with .key and .text). `today`: the date in the user's time zone, to
    work out "until". No user words (a scheduled task, a note-only
    message): never saved, and no model call."""
    if not users_words.strip():
        return Shaped("not_said_by_user")
    today = today or datetime.now(UTC).date()
    prompt = (
        f"Today is {today:%A} {today.isoformat()}.\n"
        f"The user's latest message: {users_words[:1500]}\n"
        f"What the assistant wants to save: {what[:500]}\n"
        f"Saved already:\n{_saved(saved)}"
    )
    client = fast_client(LLMUsage(Feature.AGENT_MEMORY, user_id))
    return parse_shape(await acomplete(client, _SHAPE_PROMPT, prompt, 300, _SHAPE_FORMAT, 0.0))


def parse_matching(raw: str, items: Sequence[Any]) -> list[Any]:
    numbers = json.loads(raw).get("numbers") or []
    picked = {n for n in numbers if isinstance(n, int) and 1 <= n <= len(items)}
    return [items[n - 1] for n in sorted(picked)]


async def matching(request: str, items: Sequence[Any], *, user_id: uuid.UUID) -> list[Any]:
    """Which of `items` (preferences and memories, anything with .text) the
    user's "forget ..." means."""
    if not items:
        return []
    numbered = "\n".join(f"{i}. {item.text}" for i, item in enumerate(items, 1))
    client = fast_client(LLMUsage(Feature.AGENT_MEMORY, user_id))
    raw = await acomplete(client, _MATCH_PROMPT, f"What they asked: {request[:500]}\n\nSaved about them:\n{numbered}",
                          200, _MATCH_FORMAT, 0.0)
    return parse_matching(raw, items)
