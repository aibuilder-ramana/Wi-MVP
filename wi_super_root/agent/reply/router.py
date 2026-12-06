"""The reply router: on every message, before the agent, one small call
(fast model, structured output, metered as agent.confirmation under the
daily budget) decides what the message is:

    answer   it answers one waiting item - which one, and which answer
             (yes / no / an option / the details / Just suggest)
    modify   it changes a detail of one waiting draft ("make it 3pm")
    which    it answers something, but it can't tell which item
    ack      a thanks, ok, a greeting or small talk - nothing to do
    rubbish  random characters or text with no meaning in any language
    new      a new request or question - the agent handles it

It sees every waiting item (agent/waiting/store.py) with what each answer
means, the last CONFIRM_TURNS turns (agent/memory/chat/window.py) and the
message. Why the last turns: a "yes" to "want more options?" is not a yes
to the email draft from an hour ago. Why every item: with two drafts
waiting, "send the one to Ravi" names one of them. When unsure it says
which or new - Wi never guesses which item to send, book or delete.

For an answer to questions (clarifying questions, the plan offer, a tool's
missing details) it also writes the complete request, the original with
the answers in ("Prepare for an LLD interview for a backend role in 2
weeks"), and `rest`: a new request in the same message, if any.

What happens next is reply/handle.py. Judged by meaning, not by matching
words ("book it", a thumbs-up and "haan" are all yeses).
"""
import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.agent.waiting import store as pending
from wi_super_root.agent.waiting.store import Item

logger = logging.getLogger("wi_super_root.agent.reply.router")

DECISIONS = ("answer", "modify", "which", "ack", "rubbish", "new")
MAX_OUTPUT_TOKENS = 300
ACK_MAX_CHARS = 200

_PROMPT = """A personal WhatsApp assistant, Wi, may be waiting for the user's answer to some things: drafts it showed them (an email, a calendar event, a food order...), questions it asked (about a reminder, details it needs, clarifying questions before answering) or an offer. You get the waiting items (newest first, maybe none), what each possible answer to each item means, the last few messages, and the user's new message. Decide what the new message is.

"decision":
- "answer" - it answers one waiting item: "yes", "send it", "book it", "go ahead", "no", "cancel", "the second one", "all future ones", a thumbs-up, the details Wi asked for, "just suggest", in any language or wording. "item" is that item's id and "answer" the code of the answer it gives.
- "modify" - it changes a detail of one waiting draft ("make it 3pm", "add Priya", "say thanks instead"). "item" is its id.
- "which" - it answers something but you can't tell which waiting item: a bare "yes" with two items waiting and the last messages don't show which one Wi just asked about.
- "ack" - it only thanks, acknowledges, greets or makes small talk ("thanks", "ok", "great", "hi", "good morning", "how are you"), with nothing to do. "reply" is Wi's short, warm reply in the user's language (under 150 characters, no emoji, no question unless it's a greeting: "Hi! What can I help with?").
- "rubbish" - random characters or text that means nothing in any language ("asdfgh", "jjjj kk"). A short word in another language, a name, a number or a typo of a real request is NOT rubbish.
- "new" - a new request or question, or a reply to something else Wi said in the last messages (a "yes" to "want more options?" is not a yes to a draft).

Rules:
- Details: for an item where Wi asked the user for details or clarifying questions, a message that gives any of them is "answer" with code "g", even if other messages came in between; "never mind" / "forget it" is "n".
- A reply to the question Wi asked MOST RECENTLY belongs to that question, not to an older waiting item.
- Parked items (marked "(parked ...)") were interrupted by a newer question: prefer the newest item that is not parked; pick a parked one only if the message clearly gives its details or names it.
- Which item: the one Wi's latest message showed or asked about, or the one the message names ("the email to Ravi"). If the last messages don't mention any waiting item, a bare "yes"/"no" with exactly one item waiting still answers that item, unless it clearly replies to something else Wi said.
- A thanks or "ok" right after Wi asked questions or showed a draft is "ack", not an answer: the item stays waiting.
- Never pick an answer code that isn't listed for that item.

"request": only for "answer" to an item whose answers include "g", "s" or "m" (details, clarifying questions, the plan offer) - the complete request in the user's words, the original with their answers in, as one sentence ("Prepare for an LLD interview for a backend role in 2 weeks"). Otherwise "".
"rest": for "answer", a new request in the same message that is not part of the answer ("yes send it, and what's on tomorrow?" -> "what's on tomorrow?"). Otherwise "".
"reply": only for "ack". Otherwise "".
"item" and "answer": "" when not used."""

_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "reply_router",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["decision", "item", "answer", "request", "rest", "reply"],
            "properties": {
                "decision": {"type": "string", "enum": list(DECISIONS)},
                "item": {"type": "string"},
                "answer": {"type": "string"},
                "request": {"type": "string"},
                "rest": {"type": "string"},
                "reply": {"type": "string"},
            },
        },
    },
}


@dataclass(frozen=True)
class Decision:
    decision: str                 # one of DECISIONS
    item: str = ""                # the item's ref (store.ref)
    answer: str = ""              # an answer code from that item's answers
    context: str = ""             # for store.DETAILS_ANSWER: what was waiting (store.describe)
    request: str = ""             # the complete request, for answers to questions
    rest: str = ""                # a new request in the same message
    reply: str = ""               # for ack: Wi's short reply

    def note(self) -> str | None:
        """The note put in front of the message for the agent - only for a
        tool's missing details, which the agent carries on with the tool
        (until clarify answers them in code). None for everything else."""
        if self.decision == "answer" and self.answer == pending.DETAILS_ANSWER and self.context:
            return (f"[Pending-action classifier: DETAILS item={self.item} - the user is giving the details for: "
                    f"{self.context}. Carry that request on now with what they said and what was already given.]")
        return None


NEW = Decision("new")


def _items_text(items: Sequence[Item]) -> str:
    if not items:
        return "(nothing is waiting)"
    blocks = []
    for item in items:
        answers = "; ".join(f'"{code}" = {meaning}' for code, meaning in item.answers)
        blocks.append(f"- item {item.ref}: {item.text}\n  answers: {answers}")
    return "\n".join(blocks)


def parse(raw: str, items: Sequence[Item]) -> Decision:
    """The model's JSON, checked against what is actually waiting: an item
    that doesn't exist or an answer it doesn't take is never acted on."""
    data = json.loads(raw)
    decision = data.get("decision") if data.get("decision") in DECISIONS else "new"
    if decision == "which":
        return Decision("which") if items else NEW
    if decision in ("rubbish", "new"):
        return Decision(decision)
    if decision == "ack":
        return Decision("ack", reply=str(data.get("reply") or "").strip()[:ACK_MAX_CHARS])
    item = next((i for i in items if i.ref == str(data.get("item") or "").strip().lower()), None)
    if item is None:
        return Decision("which") if decision == "answer" and items else NEW
    if decision == "modify":
        return Decision("modify", item.ref)
    answer = str(data.get("answer") or "").strip().lower()
    if answer not in {code for code, _ in item.answers}:
        return Decision("which")
    return Decision("answer", item.ref, answer, request=str(data.get("request") or "").strip(),
                    rest=str(data.get("rest") or "").strip())


async def decide(
    message: str, recent: Sequence[Exchange], items: Sequence[Item], *, user_id: uuid.UUID,
) -> Decision:
    """New (the agent handles the message as usual) on any failure - never
    a wrong yes."""
    if not message.strip():
        return NEW
    prompt = (
        f"Waiting for the user's answer (newest first):\n{_items_text(items)}\n\n"
        f"The last messages (oldest first):\n{memory_context.as_text(recent) or '(none)'}\n\n"
        f"The user's new message: {message[:1000]}"
    )
    try:
        client = fast_client(LLMUsage(Feature.AGENT_CONFIRMATION, user_id))
        decision = parse(await acomplete(client, _PROMPT, prompt, MAX_OUTPUT_TOKENS, _FORMAT, 0.0), items)
    except Exception:
        logger.exception("reply router failed, treating the message as new")
        return NEW
    if decision.answer == pending.DETAILS_ANSWER:
        text = next((i.text for i in items if i.ref == decision.item), "")
        return Decision(decision.decision, decision.item, decision.answer, text, decision.request, decision.rest)
    return decision


WHICH_ONE = "Which one do you mean?"


def which_one(items: Sequence[Item]) -> str:
    """Wi's whole reply when a message answers something but it can't tell
    which waiting item: the question, naming each one."""
    return "\n".join([WHICH_ONE, *(f"- {item.text}" for item in items)])
