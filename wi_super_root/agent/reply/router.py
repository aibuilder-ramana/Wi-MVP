"""The reply router: on every message, before the agent, one small call
(fast model, structured output, metered as agent.confirmation under the
daily budget) decides what the message is:

    answer   it answers one waiting item - which one, and which answer
             (yes / no / an option / the details / Just suggest)
    modify   it changes a detail of one waiting draft ("make it 3pm")
    which    it answers something, but it can't tell which item
    check    it could be the answer to one waiting item OR a new request -
             both fit (an email's content can be any text): Wi asks which
    repeat   show a waiting item again ("what was the draft?", "kya bola?")
    ack      a thanks, ok, a greeting or small talk - nothing to do
    rubbish  random characters or text with no meaning in any language
    new      a new request or question - the agent handles it

It sees every waiting item (agent/waiting/store.py) with what each answer
means, the last CONFIRM_TURNS turns (agent/memory/chat/window.py) and the
message. Why the last turns: a "yes" to "want more options?" is not a yes
to the email draft from an hour ago. Why every item: with two drafts
waiting, "send the one to Ravi" names one of them. When unsure it says
which or new - Wi never guesses which item to send, book or delete.

One message can answer several items ("yes send it, and tomorrow for the
reminder"): one answer each, in order (Decision.more), all carried out.
For an answer to questions (clarifying questions, the plan offer, a tool's
missing details) it also writes the complete request, the original with
the answers in ("Prepare for an LLD interview for a backend role in 2
weeks"), and `rest`: a new request in the same message, if any.

It also says how sure it is (0-100) that its reading - the decision, the
item and the answer - is right. Below SURE_ENOUGH, Wi doesn't act on it:
it asks, with every waiting item as a button and [Something new]
(reply/handle.py). Every waiting item is read - those that timed out too,
marked so; one of those is only answered after the user picks it.

What happens next is reply/handle.py. Judged by meaning, not by matching
words ("book it", a thumbs-up and "haan" are all yeses).
"""
import json
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.agent.waiting import store as pending
from wi_super_root.agent.waiting.store import Item

logger = logging.getLogger("wi_super_root.agent.reply.router")

DECISIONS = ("answer", "modify", "which", "check", "repeat", "ack", "rubbish", "new")
MAX_OUTPUT_TOKENS = 500
ACK_MAX_CHARS = 200
WORDS_FOUND = 0.6             # share of an answer's words that must be in the message
SURE_ENOUGH = 90              # below this, Wi asks which item (or something new) instead of acting

_PROMPT = """A personal WhatsApp assistant, Wi, may be waiting for the user's answer to some things: drafts it showed them (an email, a calendar event...), questions it asked (about a reminder, details it needs, clarifying questions before answering) or an offer. You get the waiting items (newest first, maybe none; some marked "(timed out ...)" - asked a while ago and never answered, still waiting), what each possible answer to each item means, the last few messages, and the user's new message. Decide what the new message is.

"decision":
- "answer" - it answers one or more waiting items: "yes", "send it", "book it", "go ahead", "no", "cancel", "the second one", "all future ones", a thumbs-up, the details Wi asked for, "just suggest", in any language or wording. "answers" has one entry per item it answers.
- "modify" - it changes a detail of one waiting draft ("make it 3pm", "add Priya", "say thanks instead"). "answers" has one entry: that item, with answer "".
- "which" - it answers something but you can't tell which waiting item: a bare "yes" with two items waiting and the last messages don't show which one Wi just asked about.
- "check" - you can't tell whether it answers one waiting item or is a new request: both readings are reasonable. Wi asked "What should the email say?" and the user writes "i want to prepare for the IAS exam" - that could be the email's text or a new goal. "answers" has one entry: that item, with the answer it would be. Wi then asks the user. Never for a plain yes/no, an obvious answer or an obvious new request.
- "ack" - it only thanks, acknowledges, greets or makes small talk ("thanks", "ok", "great", "hi", "good morning", "how are you"), with nothing to do. "reply" is Wi's short, warm reply in the user's language (under 150 characters, no emoji, no question unless it's a greeting: "Hi! What can I help with?").
- "repeat" - they ask to see a waiting item again or what Wi asked ("show me the draft again", "what was the question?", "kya bola?", "say that again"). "answers" has one entry: that item, with answer "" - or [] if they don't say which (the newest is shown). Asking Wi to try again, retry, redo or answer their last request once more ("retry last prompt again", "try again", "do it again", "phir se try karo") is "new", not "repeat".
- "rubbish" - random characters or text that means nothing in any language ("asdfgh", "jjjj kk"). A short word in another language, a name, a number or a typo of a real request is NOT rubbish.
- "new" - a new request or question, or a reply to something else Wi said in the last messages (a "yes" to "want more options?" is not a yes to a draft). A message that asks Wi to do, find, plan, remind, send or explain something is "new" even while Wi waits for an answer, details or an offer - unless it plainly gives what Wi asked for.

Rules:
- Details: for an item where Wi asked the user for details or clarifying questions, a message that plainly gives any of them - it fits what Wi asked - is "answer" with code "g", even if other messages came in between; "never mind" / "forget it" is "n". A message that clearly starts something else is "new" ("remind me to call mom at 5", "what's the weather?"); one that could be either is "check".
- Offers ("Want to turn this into a plan?"): answered only by words that accept or decline the offer ("yes", "make it a plan", "no thanks"). A new request right after an offer is "new", never a yes to it: "remind me at 7:25 to call mom" after the plan offer -> "new", answers [].
- A reply to the question Wi asked MOST RECENTLY belongs to that question, not to an older waiting item.
- Parked items (marked "(parked ...)") were interrupted by a newer question: prefer the newest item that is not parked; pick a parked one only if the message clearly gives its details or names it.
- Which item: the one Wi's latest message showed or asked about, or the one the message names ("the email to Ravi"). If the last messages don't mention any waiting item, a bare "yes"/"no" with exactly one item waiting still answers that item, unless it clearly replies to something else Wi said.
- A thanks or "ok" right after Wi asked questions or showed a draft is "ack", not an answer: the item stays waiting.
- Never pick an answer code that isn't listed for that item.
- One message can answer several items ("yes send the email, and tomorrow for the reminder" -> the email "y" and the reminder "2"): one entry for each, in the order the message gives them, never the same item twice. Only include an item the message clearly answers; if one part can't be placed, the decision is "which".

"answers": for "answer", "modify" and "check", a list of {"item": its id, "answer": the code, "words": ..., "request": ...}; [] otherwise. "words" are the exact words of the new message that give this answer, copied character for character ("yes send it", "tomorrow", "Kerala, 4 days") - never words of the "rest". "request" is only for an item whose answers include "g", "s" or "m" (details, clarifying questions, the plan offer) - the complete request in the user's words, the original with their answers in, as one sentence ("Prepare for an LLD interview for a backend role in 2 weeks"); otherwise "".
"rest": for "answer", a new request in the same message that answers nothing waiting ("yes send it, and what's on tomorrow?" -> "what's on tomorrow?"). Otherwise "".
"reply": only for "ack". Otherwise "".
"sure": how sure you are, 0-100, that your whole reading is right - the decision, the item and the answer. 95+ only when no other reading is reasonable: "yes" right after Wi showed one draft; "what's the weather?" with only an email question waiting. Lower it whenever the message could be for a different waiting item, could be new instead of an answer (or an answer instead of new), or names nothing and several items could take it. Below 90 Wi asks the user, with every waiting item as a button - so when in doubt, say so. Timed-out items: pick one only if the message clearly is about it."""

_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "reply_router",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["decision", "answers", "rest", "reply", "sure"],
            "properties": {
                "decision": {"type": "string", "enum": list(DECISIONS)},
                "answers": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["item", "answer", "words", "request"],
                    "properties": {"item": {"type": "string"}, "answer": {"type": "string"}, "words": {"type": "string"},
                                   "request": {"type": "string"}},
                }},
                "rest": {"type": "string"},
                "reply": {"type": "string"},
                "sure": {"type": "integer"},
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
    more: tuple["Decision", ...] = ()   # the same message's answers to other items, in order
    sure: int = 100               # the router's confidence (0-100); a tap or a swipe-reply is 100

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
        late = " (timed out - asked a while ago, never answered)" if item.timed_out else ""
        blocks.append(f"- item {item.ref}{late}: {item.text}\n  answers: {answers}")
    return "\n".join(blocks)


def _matches(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The model's answers: the list, or (older replies) one flat item."""
    answers = data.get("answers")
    if isinstance(answers, list):
        return [a for a in answers if isinstance(a, dict)]
    return [data] if data.get("item") else []


def parse(raw: str, items: Sequence[Item], message: str | None = None) -> Decision:
    """The model's JSON, checked against what is actually waiting: an item
    that doesn't exist or an answer it doesn't take is never acted on - and
    if any one answer can't be placed, none is (which)."""
    return checked(raw, items, message)[0]


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().strip(".,!?;:\"'").lower()


def _words_problem(match: dict[str, Any], message: str, rest: str) -> str | None:
    """The answer's own words must be in the message and not only in the
    new request beside it. Live 2026-12-07: "reminde me on 7:25 ist to call
    mom" right after the plan offer came back as "make it a plan" with the
    whole message as the rest - and the IAS plan was answered again.
    "rest": the words are the new request (drop the answer); "missing":
    they aren't in the message; None: fine."""
    words = _normalize(str(match.get("words") or ""))
    said = _normalize(message)
    tokens = words.split()
    # A model may fix a typo or a space while copying: most of its words must be there, not all.
    if not tokens or (words not in said and sum(t in said.split() for t in tokens) < WORDS_FOUND * len(tokens)):
        return "missing"
    if rest and words in _normalize(rest):
        return "rest"
    return None


def _no_answer(decision: str, data: dict[str, Any], items: Sequence[Item]) -> Decision:
    """ack: Wi's short reply; repeat: the item named, if it is waiting."""
    if decision == "ack":
        return Decision("ack", reply=str(data.get("reply") or "").strip()[:ACK_MAX_CHARS])
    named = next((i.ref for i in items if i.ref == str((_matches(data) or [{}])[0].get("item") or "").strip().lower()), "")
    return Decision("repeat", named)


def _check(data: dict[str, Any], items: Sequence[Item]) -> tuple[Decision, str]:
    """Answer or new - Wi asks. Only for an item that is waiting and an
    answer it takes; otherwise the message is new."""
    match = (_matches(data) or [{}])[0]
    item = next((i for i in items if i.ref == str(match.get("item") or "").strip().lower()), None)
    answer = str(match.get("answer") or "").strip().lower()
    if item is None or answer not in {code for code, _ in item.answers}:
        return NEW, ""
    return Decision("check", item.ref, answer, request=str(match.get("request") or "").strip()), ""


def _sure(data: dict[str, Any]) -> int:
    """The model's confidence, 0-100. Missing (an old reply without it): 100,
    as before - the strict schema always asks for it."""
    try:
        return max(0, min(100, int(data.get("sure", 100))))
    except (TypeError, ValueError):
        return 0


def checked(raw: str, items: Sequence[Item], message: str | None = None) -> tuple[Decision, str]:
    """_checked(), with the model's confidence on the decision."""
    decision, problem = _checked(raw, items, message)
    return replace(decision, sure=_sure(json.loads(raw))), problem


def _checked(raw: str, items: Sequence[Item], message: str | None = None) -> tuple[Decision, str]:  # noqa: PLR0911, C901 - one return per decision
    """parse(), plus what was wrong when the model named an item that isn't
    waiting or an answer that item doesn't take ("" when nothing was) - so
    decide() can give it one more try before asking "which one?". With the
    message, each answer's words are checked too (_words_problem): an
    answer made only of the new request is dropped, and with none left the
    whole message is new."""
    data = json.loads(raw)
    decision = data.get("decision") if data.get("decision") in DECISIONS else "new"
    if decision == "which":
        return (Decision("which") if items else NEW), ""
    if decision in ("rubbish", "new"):
        return Decision(decision), ""
    if decision in ("ack", "repeat"):
        return _no_answer(decision, data, items), ""
    if decision == "check":
        return _check(data, items)
    by_ref = {i.ref: i for i in items}
    found: list[Decision] = []
    rest = str(data.get("rest") or "").strip()
    dropped = False
    for match in _matches(data):
        words = _words_problem(match, message, rest) if message is not None and decision == "answer" else None
        if words == "rest":
            dropped = True
            continue
        if words == "missing":
            return (Decision("which") if items else NEW), f'the words for item {match.get("item")} are not in the message'

        ref = str(match.get("item") or "").strip().lower()
        item = by_ref.get(ref)
        if item is None:
            return (Decision("which") if decision == "answer" and items else NEW), f'item "{ref}" is not waiting'
        if decision == "modify":
            return Decision("modify", item.ref), ""
        answer = str(match.get("answer") or "").strip().lower()
        if answer not in {code for code, _ in item.answers}:
            return Decision("which"), f"item {item.ref} does not take the answer '{answer}'"
        if all(d.item != item.ref for d in found):
            found.append(Decision("answer", item.ref, answer, request=str(match.get("request") or "").strip()))
    if not found:
        if dropped:
            return NEW, ""                     # every "answer" was the new request: the whole message is new
        return (Decision("which") if decision == "answer" and items else NEW), ""
    first, *more = found
    return Decision("answer", first.item, first.answer, request=first.request,
                    rest=rest, more=tuple(more)), ""


RETRY_NOTE = ("\n\nYour previous reply was not valid: {problem}. Use only the item ids listed above, only "
              "the answer codes listed for that item, and copy each answer's words exactly from the message.")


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
        decision, problem = checked(await acomplete(client, _PROMPT, prompt, MAX_OUTPUT_TOKENS, _FORMAT, 0.0), items,
                                    message)
        if problem:
            # One more try with what was wrong; still wrong: "which one?" (never a guess).
            logger.info("reply router named something not waiting; trying once more", extra={"problem": problem})
            retry = RETRY_NOTE.format(problem=problem)
            decision, problem = checked(await acomplete(client, _PROMPT, prompt + retry, MAX_OUTPUT_TOKENS, _FORMAT, 0.0),
                                        items, message)
    except Exception:
        logger.exception("reply router failed, treating the message as new")
        return NEW
    return _with_context(decision, items)


def _with_context(decision: Decision, items: Sequence[Item]) -> Decision:
    """A details answer carries what was waiting (for the agent's note)."""
    def one(d: Decision) -> Decision:
        if d.answer != pending.DETAILS_ANSWER:
            return d
        return replace(d, context=next((i.text for i in items if i.ref == d.item), ""))
    return replace(one(decision), more=tuple(one(d) for d in decision.more))


WHICH_ONE = "Which one do you mean?"


def which_one(items: Sequence[Item]) -> str:
    """Wi's whole reply when a message answers something but it can't tell
    which waiting item: the question, naming each one."""
    return "\n".join([WHICH_ONE, *(f"- {item.text}" for item in items)])
