"""Narrow, structured classifier for "does this message confirm/cancel
the thing we just drafted" - shared by email and calendar, run once per
turn in graph.py BEFORE the main tool-calling agent, whenever exactly one
draft is pending (see _pending_actions.describe_single_pending_action).

Why this exists: a hardcoded list of example confirmation words in the
main system prompt ("yes", "confirm", "go ahead", ...) is the same
brittleness as hardcoded regex - "book it" tested live and didn't match
it, and unrelated_kinds the model kept asking again instead of noticing
intent. Same convention as wi_consumers/wi_rag/answer/helpers.py's classify_message:
one word out of a fixed label set, from a dedicated fast-tier call, not
pattern matching against examples baked into a much longer prompt that's
also juggling everything else the agent does.
"""
import asyncio
import logging
import uuid

from llm_gateway.clients import LLMClient, build_client
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings

from ..config import get_settings

logger = logging.getLogger("wi_super_root.agent.helpers._confirmation_classifier")

_LABELS = ("CONFIRM", "CANCEL", "MODIFY", "UNRELATED")

_BASE_SYSTEM_PROMPT = """A personal assistant just drafted something for the user (an email or a calendar event) and is waiting to hear whether to go ahead. You're given what's pending and the user's very next message. Classify that message as exactly one word, nothing else:

- CONFIRM - the user wants the assistant to proceed with the pending draft, in any phrasing - not just the words "yes"/"confirm". "book it", "send it", "go ahead", "do it", "sounds good", "proceed", a thumbs-up emoji, or anything else that reads as a clear green light all count. Judge by meaning, not by matching exact words.
- CANCEL - the user wants the draft dropped/discarded ("no", "cancel", "don't", "nevermind", "scrap it").
- MODIFY - the user is changing a detail of the SAME draft (a different time, recipient, subject, wording) rather than agreeing or declining outright.
- UNRELATED - the message isn't actually about the pending draft at all - a new, different request or question.

Examples: pending "an email to x@y.com with subject 'hi'", message "yes" -> CONFIRM. pending "a calendar event 'Standup' from tomorrow 9am to 10am", message "book it" -> CONFIRM. message "change it to 3pm" -> MODIFY. message "actually don't bother" -> CANCEL. message "what's the weather today" -> UNRELATED. These are illustrations, not an exhaustive list - judge any other phrasing by what it actually means in context.
"""

# With the Nudges plumbing on, a pending reminder question (cancel it? turn
# reminders on?) is something "yes" can answer too.
_NUDGES_SYSTEM_PROMPT = _BASE_SYSTEM_PROMPT.replace(
    "A personal assistant just drafted something for the user (an email or a calendar event) and is waiting to hear whether to go ahead.",
    "A personal assistant just drafted something for the user (an email, a calendar event) or asked them a yes/no question about a reminder (cancelling it, turning reminders on) and is waiting to hear whether to go ahead.",
)


def _system_prompt() -> str:
    return _NUDGES_SYSTEM_PROMPT if get_data_access_settings().feature_flags.nudges_plumbing_enabled else _BASE_SYSTEM_PROMPT



def fast_client(usage: LLMUsage) -> LLMClient:
    """The agent's fast model, for small structured calls (this classifier,
    the nudges time-phrase fallback)."""
    cfg = get_settings().agent
    model = cfg.fast_model or cfg.model
    api_key = cfg.anthropic_api_key if cfg.provider == "anthropic" else cfg.openai_api_key
    return build_client(cfg.provider, model, api_key, usage=usage)


async def classify_pending_reply(message: str, pending_description: str, *, user_id: uuid.UUID) -> str:
    """Returns one of _LABELS. Defaults to UNRELATED on any failure - the
    safe default, since graph.py only ACTS on CONFIRM/CANCEL as a strong
    hint and otherwise leaves the main agent's own judgment untouched;
    UNRELATED means "don't inject a hint, behave as if nothing were
    pending", never a false CONFIRM/CANCEL.
    """
    try:
        client = fast_client(LLMUsage(Feature.AGENT_CONFIRMATION, user_id))
        user_prompt = f"Pending: {pending_description}\nUser's message: {message!r}"
        result = await asyncio.to_thread(client.complete, _system_prompt(), user_prompt, 10, None, 0.0)
        label = result.strip().upper()
        if label in _LABELS:
            return label
    except Exception:
        logger.exception("classify_pending_reply failed, defaulting to UNRELATED")
    return "UNRELATED"
