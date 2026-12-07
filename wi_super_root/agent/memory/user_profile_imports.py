"""What an assistant (Claude, ChatGPT) tells Wi about its user through Wi's
connector (wi-web-service's MCP server -> internal_api.py ->
claude_connector.py).

The assistant drafts it from what it already knows about the user plus a
short interview, shows the user the exact text, and sends only what they
approved:

    summary   a few paragraphs about them, kept whole in
              user_profile_imports (one per user and assistant; a new one
              replaces it). Wi's agent reads it through about_me.
    items     short facts and preferences, saved like "remember ..." -
              preferences (user_preferences.py) or memories (user_memories.py) - with
              source "claude" / "chatgpt".

The user's approval in the assistant stands in for "the user said it"
(MEMORY_DESIGN hard rule 1). The other rules still hold, checked here in
one small model call (fast model, structured output, metered as
agent.memory under the daily budget) before anything is stored:
- never a secret or a sensitive number: codes, passwords, card or account
  numbers, ID numbers, amounts of money, a full street address, anyone's
  phone number or email - dropped from items, cut from the summary;
- where they live and their time zone stay identity, asked by Wi itself
  (only area and city, user_location_area_city), so they are not saved.

    current(user_id, source)       what Wi knows now, for the assistant
    save(user_id, source, ...)     check and store an approved profile
"""
import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import UserProfileImport
from wi_common.db.session import db_manager
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory import user_memories as user_memory
from wi_super_root.agent.memory import user_preferences as user_preferences
from wi_super_root.agent.memory.save_checks import PLACES, Shaped, parse_shape

logger = logging.getLogger("wi_super_root.agent.memory.user_profile_imports")

SOURCES = ("claude", "chatgpt", "assistant")
SUMMARY_MAX = 6000
MAX_ITEMS = 30
ITEM_MAX = 300

_PROMPT = """A personal assistant, Wi, is saving what another AI assistant wrote about their shared user. The user read it and approved sending it to Wi.

You get the summary and a numbered list of items, plus what Wi has saved already.

For "summary": return it unchanged, except cut out any code, password, PIN, card, bank or account number, ID number, amount of money, full street address or house number, and anyone's phone number or email address. Keep everything else, with the same wording. "" if nothing is left.

For each item, in the same order, return "reason":
- "sensitive" if it contains any of the things above.
- "location" if it is only where the user lives or is based; "timezone" if it is only their time zone.
- "nothing_to_remember" if there is nothing lasting about the user in it.
- Otherwise "ok".

When "ok":
- "place": "preference" if it should change how Wi answers EVERY time - language, tone, length, what to call them, diet, allergies, likes and dislikes, how they want things done. "memory" for a fact about their life, work or history that matters only sometimes.
- "text": one short sentence about the user, at most 200 characters, without "the user" ("Vegetarian", "Builds getWi, a personal assistant on WhatsApp").
- "key": a short lowercase snake_case name for what it is about, so a later change replaces it ("diet", "job", "project:getwi"). If it updates something already saved, use that one's key exactly.
- "importance": 1-10 (health and safety 8+, work and family 6, everyday things 5, small details 3).
- "triggers": for a memory, up to 5 short words or phrases a later message might use when it matters; [] for a preference.
Otherwise "text" is "", "key" is "", "importance" 0, "triggers" [], "place" "memory"."""

_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["reason", "place", "text", "key", "importance", "triggers"],
    "properties": {
        "reason": {"type": "string", "enum": ["ok", "sensitive", "location", "timezone", "nothing_to_remember"]},
        "place": {"type": "string", "enum": list(PLACES)},
        "text": {"type": "string"},
        "key": {"type": "string"},
        "importance": {"type": "integer"},
        "triggers": {"type": "array", "items": {"type": "string"}},
    },
}
_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "imported_profile",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["summary", "items"],
            "properties": {"summary": {"type": "string"}, "items": {"type": "array", "items": _ITEM}},
        },
    },
}


@dataclass(frozen=True)
class Checked:
    summary: str
    items: tuple[Shaped, ...]


def parse_checked(raw: str, count: int) -> Checked:
    """The model's answer; an item it skipped counts as not saved."""
    data = json.loads(raw)
    shaped = tuple(parse_shape(json.dumps(item)) for item in (data.get("items") or [])[:count])
    shaped += tuple(Shaped("nothing_to_remember") for _ in range(count - len(shaped)))
    return Checked(str(data.get("summary") or "").strip()[:SUMMARY_MAX], shaped)


def _saved(items: Sequence[Any]) -> str:
    return "\n".join(f"- [{getattr(i, 'key', None) or 'no key'}] {i.text}" for i in items[:80]) or "(nothing yet)"


async def check(summary: str, items: Sequence[str], saved: Sequence[Any], *, user_id: uuid.UUID) -> Checked:
    numbered = "\n".join(f"{n}. {text}" for n, text in enumerate(items, 1)) or "(none)"
    prompt = f"Summary:\n{summary or '(none)'}\n\nItems:\n{numbered}\n\nSaved already:\n{_saved(saved)}"
    client = fast_client(LLMUsage(Feature.AGENT_MEMORY, user_id))
    raw = await acomplete(client, _PROMPT, prompt, 3000, _FORMAT, 0.0)
    return parse_checked(raw, len(items))


async def current(user_id: uuid.UUID, source: str) -> dict[str, Any]:
    """What Wi knows about the user now - so the assistant can skip what's
    there and show what it would change."""
    async with db_manager.session() as session:
        prefs = await user_preferences.active(session, user_id)
        memories = await user_memory.active(session, user_id)
        summary = (await session.execute(select(UserProfileImport).where(
            UserProfileImport.user_id == user_id, UserProfileImport.source == source,
        ))).scalar_one_or_none()
    return {
        "preferences": [p.text for p in prefs],
        "memories": [m.text for m in memories],
        "summary_from_this_assistant": summary.summary if summary else None,
        "summary_updated": summary.updated_at.date().isoformat() if summary else None,
    }


@dataclass
class Result:
    summary_saved: bool = False
    saved: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)


async def save(user_id: uuid.UUID, source: str, summary: str, items: Sequence[str]) -> Result:
    """Check, then store the approved summary and items in one transaction."""
    source = source if source in SOURCES else "assistant"
    items = [i.strip()[:ITEM_MAX] for i in items if i.strip()][:MAX_ITEMS]
    summary = summary.strip()[:SUMMARY_MAX]
    async with db_manager.session() as session:
        saved_now = [*await user_preferences.active(session, user_id), *await user_memory.active(session, user_id)]
    checked = await check(summary, items, saved_now, user_id=user_id)
    result = Result()
    async with db_manager.session() as session:
        row = (await session.execute(select(UserProfileImport).where(
            UserProfileImport.user_id == user_id, UserProfileImport.source == source,
        ))).scalar_one_or_none()
        if checked.summary:
            if row is None:
                row = UserProfileImport(user_id=user_id, source=source, summary=checked.summary)
                session.add(row)
                await session.flush()
            else:
                row.summary = checked.summary
            result.summary_saved = True
        source_ref = str(row.id) if row is not None else None   # the import it came with
        for original, shaped in zip(items, checked.items, strict=True):
            if not shaped.ok:
                result.skipped.append({"item": original, "why": shaped.reason})
            elif shaped.place == "preference":
                await user_preferences.save(session, user_id, key=shaped.key, text_=shaped.text, source=source,
                                            source_ref=source_ref)
                result.saved.append(shaped.text)
            else:
                await user_memory.save(session, user_id, text_=shaped.text, key=shaped.key or None,
                                       importance=shaped.importance, triggers=shaped.triggers, source=source,
                                       source_ref=source_ref)
                result.saved.append(shaped.text)
        await session.commit()
    logger.info("assistant profile saved", extra={
        "user_id": str(user_id), "source": source, "saved": len(result.saved), "skipped": len(result.skipped),
        "summary_saved": result.summary_saved,
    })
    return result
