"""Does a message typed on the website start a new topic - a new conversation?

Owner, 2026-12-29: one web chat for everything (2026-12-15) hid past
conversations and mixed topics in one thread, so Wi's recent turns and the
chat's name were about something else. Each web chat is one topic again;
this decides, before the agent runs, whether the message continues the open
chat or starts a new one.

One small call (the agent's fast model, structured output, metered as
agent.topic under the daily LLM budget) sees the chat's name, its last few
turns (the user's and Wi's words only, never tool results) and the new
message. A new conversation only when the model is sure (>= SURE); answers
to Wi's questions, yes/no, thanks, corrections and follow-ups always stay.
Any failure: the message stays where it is. Never logs the text.
"""
import json
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory.chat import window as memory_context

logger = logging.getLogger("wi_super_root.agent.reply.topic")

SURE = 85
RECENT_TURNS = 3
MAX_OUTPUT_TOKENS = 80
TITLE_CHARS = 60

_PROMPT = """You decide whether a user's new message, typed in their web chat with Wi (a personal assistant), continues the current conversation or starts a different topic that deserves its own conversation.
"same": it answers Wi's questions, says yes/no/thanks, corrects or adds details, asks a follow-up ("what about economics?", "and the cost?", "make it shorter"), or is about the same problem, person, plan or decision - even with different words.
"new": a different problem or request that does not depend on the current conversation (e.g. the chat is about a child's college major and the user now asks to plan a trip to Goa, or to draft an email to their landlord).
When unsure, say "same" with low certainty. Greetings and one-word messages are "same".
"sure": 0-100, how certain you are.
"title": when "new", a short name for the new conversation (at most 6 words, in the user's language, no quotes); else "".
Return JSON {"topic": "same" | "new", "sure": <0-100>, "title": "..."}."""

_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {"name": "web_chat_topic", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["topic", "sure", "title"],
        "properties": {"topic": {"type": "string", "enum": ["same", "new"]}, "sure": {"type": "integer"},
                       "title": {"type": "string"}},
    }},
}


@dataclass(frozen=True)
class Topic:
    new: bool = False
    title: str = ""        # the new conversation's name, when new


SAME = Topic()


async def decide(message: str, chat_title: str, recent: Sequence[memory_context.Exchange], *,
                 user_id: uuid.UUID) -> Topic:
    """New only when sure; SAME on an empty chat, an empty message or any failure."""
    if not message.strip() or not recent:
        return SAME
    prompt = (f"The current conversation's name: \"{chat_title[:120]}\"\n"
              f"Its last messages (oldest first):\n{memory_context.as_text(recent)}\n\n"
              f"The user's new message: \"{message[:1000]}\"")
    try:
        raw = await acomplete(fast_client(LLMUsage(Feature.AGENT_TOPIC, user_id)), _PROMPT, prompt,
                              MAX_OUTPUT_TOKENS, _FORMAT, 0.0)
        data = json.loads(raw)
        new = data.get("topic") == "new" and int(data.get("sure") or 0) >= SURE
        title = re.sub(r"\s+", " ", str(data.get("title") or "")).strip().strip("\"'")[:TITLE_CHARS]
    except Exception:  # noqa: BLE001 - provider, budget or JSON failure: stay in the chat
        logger.warning("topic check failed - the message stays in this chat", exc_info=True)
        return SAME
    logger.info("web topic", extra={"new": new, "sure": data.get("sure")})
    return Topic(new=True, title=title) if new else SAME
