"""decide: what the user's message does to what is waiting for their answer -
the one yes/no step for drafts and reminder questions alike (pending.py).

Run once per message in graph.ainvoke_agent, before the agent, whenever
anything is waiting. One small structured call (fast model, metered as
agent.confirmation) sees every waiting item with what each answer means,
the last CONFIRM_TURNS turns (agent/memory/chat/window.py) and the message:

    answer     the message answers one item: which one, and which answer
    modify     it changes a detail of one draft ("make it 3pm")
    ask        it answers something, but it can't tell which item
    unrelated  it's about something else

Why the last turns: a "yes" to "want more options?" is not a yes to the
email draft from an hour ago. Why every item: with two drafts waiting,
"send the one to Ravi" names one of them; a bare "yes" right after Wi
showed one draft means that one. When unsure, it says ask - Wi never
guesses which item to send, book or delete.

Judged by meaning, not by matching words ("book it", a thumbs-up and
"haan" are all yeses) - no hardcoded word lists.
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
from wi_super_root.agent.tools.approvals import pending
from wi_super_root.agent.tools.approvals.pending import Item

logger = logging.getLogger("wi_super_root.agent.tools.approvals.confirm")

DECISIONS = ("answer", "modify", "ask", "unrelated")

_PROMPT = """A personal assistant, Wi, has things waiting for the user's answer: drafts it showed them (an email, a calendar event, a food order...) or questions it asked (about a reminder). You get the waiting items (newest first), what each possible answer to each item means, the last few messages, and the user's new message.

Return "decision":
- "answer" if the new message answers one waiting item - "yes", "send it", "book it", "go ahead", "no", "cancel", "the second one", "all future ones", "details?", a thumbs-up, in any language or wording. Then "item" is that item's id and "answer" is the code of the answer it gives.
- "modify" if it changes a detail of one waiting draft ("make it 3pm", "add Priya", "say thanks instead") - "item" is that item's id, "answer" is "".
- "ask" if it answers something but you can't tell which waiting item - for example a bare "yes" when two items are waiting and the last messages don't show which one Wi just asked about. "item" and "answer" are "".
- "unrelated" if it's a new request or question, or a reply to something else Wi said in the last messages (e.g. "yes" to "want more options?" is not a yes to a draft). "item" and "answer" are "".

Wi asking for details: for an item where Wi asked the user for details before doing something, a message that gives any of those details is "answer" with code "g" - even if other messages came in between - and "never mind" / "forget it" is "n". A message that is about something else is "unrelated".
A reply to the question Wi asked MOST RECENTLY belongs to that question, not to an older waiting item: if Wi's latest message asked something else (for example questions about a plan or a trip), then "just suggest", "you decide", "go ahead" or answers to those questions are "unrelated" - never the details of an older item.
Parked items: an item marked "(parked ...)" was interrupted by a newer question. Prefer the newest item that is not parked; pick a parked one only if the message clearly gives its details or names it.
Which item: the one Wi's latest message showed or asked about, or the one the message names ("the email to Ravi"). If the last messages don't mention any waiting item, a bare "yes"/"no" with exactly one item waiting still answers that item, unless it clearly replies to something else Wi said.
Judge by meaning. Never pick an answer code that isn't listed for that item."""

_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "waiting_answer",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["decision", "item", "answer"],
            "properties": {
                "decision": {"type": "string", "enum": list(DECISIONS)},
                "item": {"type": "string"},
                "answer": {"type": "string"},
            },
        },
    },
}


@dataclass(frozen=True)
class Decision:
    decision: str                 # one of DECISIONS
    item: str = ""                # the item's ref (pending.ref)
    answer: str = ""              # an answer code from that item's answers
    context: str = ""             # for pending.DETAILS_ANSWER: what was waiting (pending.describe)

    def note(self) -> str | None:
        """The bracketed note put in front of the message for the agent, or
        None (modify and unrelated: the agent handles the message itself;
        ask: code asks which item, see which_one)."""
        if self.decision != "answer":
            return None
        if self.answer == "y":
            return f"[Pending-action classifier: CONFIRM item={self.item}]"
        if self.answer == "n":
            return f"[Pending-action classifier: CANCEL item={self.item}]"
        if self.answer == pending.DETAILS_ANSWER:
            return (f"[Pending-action classifier: DETAILS item={self.item} - the user is giving the details for: "
                    f"{self.context}. Carry that request on now with what they said and what was already given.]")
        return f"[Pending-action classifier: ANSWER {self.answer} item={self.item}]"


UNRELATED = Decision("unrelated")

WHICH_ONE = "Which one do you mean?"


def which_one(items: Sequence[Item]) -> str:
    """Wi's whole reply when a message answers something but it can't tell
    which waiting item: the question, naming each one. Code sends it - Wi
    never guesses which item to send, book or delete."""
    return "\n".join([WHICH_ONE, *(f"- {item.text}" for item in items)])


def _items_text(items: Sequence[Item]) -> str:
    blocks = []
    for item in items:
        answers = "; ".join(f'"{code}" = {meaning}' for code, meaning in item.answers)
        blocks.append(f"- item {item.ref}: {item.text}\n  answers: {answers}")
    return "\n".join(blocks)


def parse(raw: str, items: Sequence[Item]) -> Decision:
    """The model's JSON, checked against what is actually waiting: an item
    that doesn't exist or an answer it doesn't take is never acted on."""
    data = json.loads(raw)
    decision = data.get("decision") if data.get("decision") in DECISIONS else "unrelated"
    if decision in ("ask", "unrelated"):
        return Decision(decision)
    item = next((i for i in items if i.ref == str(data.get("item") or "").strip().lower()), None)
    if item is None:
        return Decision("ask") if decision == "answer" else UNRELATED
    if decision == "modify":
        return Decision("modify", item.ref)
    answer = str(data.get("answer") or "").strip().lower()
    if answer not in {code for code, _ in item.answers}:
        return Decision("ask")
    return Decision("answer", item.ref, answer)


async def decide(
    message: str, recent: Sequence[Exchange], items: Sequence[Item], *, user_id: uuid.UUID,
) -> Decision:
    """Unrelated (the agent handles the message as usual) on any failure -
    never a wrong yes."""
    if not items or not message.strip():
        return UNRELATED
    prompt = (
        f"Waiting for the user's answer (newest first):\n{_items_text(items)}\n\n"
        f"The last messages (oldest first):\n{memory_context.as_text(recent) or '(none)'}\n\n"
        f"The user's new message: {message[:1000]}"
    )
    try:
        client = fast_client(LLMUsage(Feature.AGENT_CONFIRMATION, user_id))
        decision = parse(await acomplete(client, _PROMPT, prompt, 80, _FORMAT, 0.0), items)
    except Exception:
        logger.exception("decide failed, treating the message as unrelated")
        return UNRELATED
    if decision.answer == pending.DETAILS_ANSWER:
        text = next((i.text for i in items if i.ref == decision.item), "")
        return Decision(decision.decision, decision.item, decision.answer, text)
    return decision
