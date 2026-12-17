"""A second, narrow look at a typed reply that would become free text Wi
writes for someone else - an email's text (docs/agent/AGENT_ISSUES.md W-020).

Live, 10 Dec: Wi asked "What should the email say?" and the user wrote "i
have a acne problem what should i do with that." The router (one big
prompt covering every kind of waiting item) took it as the email's text
and it went into the draft - the health question was never answered. The
router has a "check" decision for exactly this case, but in a long prompt
it didn't fire, as with "i want to prepare for ias exam" before.

So when the router's answer would fill a free-text detail, one small model
call asks only this: is the reply the text to write, a question or request
for Wi itself, or could it be either? A request goes to the agent as a new
message (the email keeps waiting); "either" gets the router's own "Is this
for the email, or something new?" buttons. Any failure keeps the router's
reading, so this can only add a question, never lose an answer.
"""
import json
import logging
import uuid
from typing import Any

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import PendingAgentAction
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.waiting.store import AWAITING_KIND

logger = logging.getLogger("wi_super_root.agent.reply.second_look")

# Details whose answer is free text Wi writes for someone else: anything a
# person might type could be meant for it - or for Wi.
FREE_TEXT = frozenset({"body"})
CONTENT, REQUEST, UNSURE = "content", "request", "unsure"
MAX_OUTPUT_TOKENS = 40

_PROMPT = """Wi, a personal WhatsApp assistant, is writing something for the user and asked them a question about it. Decide what their reply is:
- "content": what should be written - the email's text or what it should say, in their words ("tell him I'll be late", "the meeting moved to 4pm", "ask her if Friday works").
- "request": a question or request for Wi itself, about their own life or something to do - their health, money, plans, a task ("I have acne, what should I do?", "what's the weather tomorrow?", "remind me at 5", "I want to prepare for the IAS exam") - not text to send.
- "unsure": both readings are reasonable.
A question meant for the recipient is "content". A question about the user's own problem, with nothing that makes it the email's message, is "request" or "unsure".
A reply that is only a link - a LinkedIn profile, a website, any URL - with no words to write is "request": they are sharing it with Wi. It is "content" only if Wi's question asked for a link to put in the message.
Return JSON {"verdict": "content" | "request" | "unsure"}."""

_FORMAT: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {"name": "second_look", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["verdict"],
        "properties": {"verdict": {"type": "string", "enum": [CONTENT, REQUEST, UNSURE]}},
    }},
}


def applies(item: PendingAgentAction) -> bool:
    """A details question still waiting for free text (an email's text)."""
    payload = item.payload or {}
    return item.kind == AWAITING_KIND and bool(FREE_TEXT & set(payload.get("needs") or []))


async def verdict(message: str, item: PendingAgentAction, *, user_id: uuid.UUID) -> str:
    """content, request or unsure. Any failure: content (the router's reading stands)."""
    payload = item.payload or {}
    prompt = (f"Wi asked: \"{payload.get('question', '')}\" (for: {payload.get('action', '')}; "
              f"their request: \"{str(payload.get('request', ''))[:300]}\")\nTheir reply: \"{message[:1000]}\"")
    try:
        client = fast_client(LLMUsage(Feature.AGENT_CONFIRMATION, user_id))
        raw = await acomplete(client, _PROMPT, prompt, MAX_OUTPUT_TOKENS, _FORMAT, 0.0)
        found = str(json.loads(raw).get("verdict") or "")
    except Exception:
        logger.warning("second look failed - the router's answer stands", exc_info=True)
        return CONTENT
    return found if found in (CONTENT, REQUEST, UNSURE) else CONTENT
