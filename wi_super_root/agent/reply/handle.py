"""What happens after the reply router (router.py) or a tapped button: the
whole reply in code, or what the agent should run with. graph.ainvoke_agent
carries out the Plan.

    yes / an option to a draft or reminder question   waiting/drafts.carry_out
    no                                                waiting/drafts.cancel
    answers / Just suggest to clarifying questions    get_answer on the complete request, in code
    Make it a plan / No thanks                        get_answer(make_plan) / "No problem."
    a tool's missing details                          agent/clarify: the draft or one more question, in code;
                                                      what code can't finish, the agent with a note
    never mind                                        "Okay, I've dropped it."
    which item?                                       "Which one do you mean?" with a button per item
                                                      (up to 3); a tap reads the message for that item
    a likely answer's button on a question            that answer, as if typed
    answer or new? (check)                            "Is this your answer to ..., or something new?"
                                                      [It's for that] [Something new]; then the answer
                                                      with the saved message, or the message as new
    show it again                                     the item once more, with its buttons
    thanks, ok, hi                                    a short reply
    rubbish                                           "Sorry, I didn't get that..."
    a change to a draft, a new request                the agent, with the message as it is
"""
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from langchain_core.runnables import RunnableConfig

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_super_root import telemetry
from wi_super_root.agent import clarify
from wi_super_root.agent.reply import router, second_look
from wi_super_root.agent.reply.router import Decision, which_one
from wi_super_root.agent.waiting import drafts, open_items, undo_send
from wi_super_root.agent.waiting import store as pending
from wi_super_root.agent.waiting.store import Item
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

logger = logging.getLogger("wi_super_root.agent.reply.handle")

RUBBISH = "Sorry, I didn't get that - what can I help with?"
ACK = "Anytime!"
JUST_SUGGEST_DETAILS = "The user said just suggest: assume anything that's missing and say what you assumed."
# The words a tap stands for, written to the chat as the user's message.
TAP_WORDS = {
    "y": "Yes", "n": "No", undo_send.UNDO_ANSWER: "Undo", pending.JUST_SUGGEST_ANSWER: "Just suggest - go ahead and assume the rest.",
    pending.MAKE_PLAN_ANSWER: "Yes, make it a plan Wi tracks with me.",
    open_items.RESUME: "Finish it", open_items.DROP: "Drop it",
    pending.FOR_THAT_ANSWER: "It's for that", pending.NEW_THING_ANSWER: "Something new",
}
CHECK_QUOTE_CHARS = 80


@dataclass
class Plan:
    """What to do with this message.

    reply       Wi's whole reply, made in code (None: not decided in code)
    tool        the step that made it, recorded in the chat like a tool call
    answer      run get_answer, in code, on this complete request
    make_plan   ... as a plan Wi tracks (the plan offer's yes)
    details     ... with this added (Just suggest)
    note        run the agent with this note in front of the message
    rest        a new request in the same message: the agent runs on it after
    words       the user's message as recorded (a tap's words)
    more        the same message's answers to other waiting items, carried
                out after this one, in order
    replaces    a draft the user is changing: once the agent has made the
                new one, the old one is closed (its [Yes] can't send stale content)"""
    reply: AgentReply | None = None
    tool: str = ""
    answer: str | None = None
    make_plan: bool = False
    details: str = ""
    note: str = ""
    rest: str = ""
    words: str = ""
    more: list["Plan"] = field(default_factory=list)
    replaces: str = ""

    @property
    def agent_runs(self) -> bool:
        return self.reply is None and self.answer is None


def _text(text: str, buttons: Sequence[Any] = ()) -> AgentReply:
    return AgentReply([OutboundMessage(text=text, buttons=[{"id": b["id"], "title": b["title"]} for b in buttons])]) \
        if text else AgentReply([])


def _from_tool(reply: tuple[str, dict[str, Any] | None]) -> AgentReply:
    """A drafts / reminder reply: its artifact's text and buttons when it has them."""
    text, artifact = reply
    if isinstance(artifact, dict) and "text" in artifact:
        return _text(str(artifact.get("text") or ""), artifact.get("buttons") or [])
    return _text(text)


def _count(decision: str, kind: str = "") -> None:
    telemetry.reply_decisions.add(1, {"decision": decision, "kind": kind or "none"})


def _option(payload: dict[str, Any], code: str) -> str:
    """The likely answer a button offered ("" if the code isn't one)."""
    options = list(payload.get("options") or [])
    index = pending.OPTION_CODES.index(code) if code in pending.OPTION_CODES else len(options)
    return str(options[index]) if index < len(options) else ""


async def _clarify_answer(user_id: uuid.UUID, item: PendingAgentAction, code: str, request: str,  # noqa: PLR0913 - one shape for every kind
                          config: RunnableConfig, message: str) -> Plan:
    ref, payload = pending.ref(item), item.payload or {}
    if option := _option(payload, code):
        # [Under 5]: the request with that answer in, as if typed.
        await open_items.close(user_id, ref)
        asked = str(payload.get("ask") or "")
        return Plan(answer=f"{payload.get('request', '')} ({asked} {option})".strip(), words=option)
    if code in (pending.DETAILS_ANSWER, pending.JUST_SUGGEST_ANSWER):
        await open_items.close(user_id, ref)
        details = JUST_SUGGEST_DETAILS if code == pending.JUST_SUGGEST_ANSWER else ""
        return Plan(answer=request or str(payload.get("request") or ""), details=details)
    await open_items.close(user_id, ref, PendingActionStatus.CANCELLED)
    return Plan(reply=_text(open_items.DROPPED), tool="drop")


async def _plan_offer_answer(user_id: uuid.UUID, item: PendingAgentAction, code: str, request: str,  # noqa: PLR0913 - one shape for every kind
                             config: RunnableConfig, message: str) -> Plan:
    await open_items.close(user_id, pending.ref(item))
    if code == pending.MAKE_PLAN_ANSWER:
        return Plan(answer=str((item.payload or {}).get("question") or request), make_plan=True)
    return Plan(reply=_text(open_items.NO_PLAN), tool="no_plan")


async def _details_answer(user_id: uuid.UUID, item: PendingAgentAction, code: str, request: str,  # noqa: PLR0913 - one shape for every kind
                          config: RunnableConfig, message: str) -> Plan:
    ref, payload = pending.ref(item), item.payload or {}
    if option := _option(payload, code):
        # [A call]: the detail, as if typed.
        plan = await _details_answer(user_id, item, pending.DETAILS_ANSWER, request, config, option)
        plan.words = option
        return plan
    if code == pending.DETAILS_ANSWER:
        finished = await clarify.answer(user_id, payload, message, config)
        if finished is not None:
            return Plan(reply=_from_tool(finished), tool=str(payload.get("tool") or "details"))
        return Plan(note=Decision("answer", ref, code, pending.describe(item)).note() or "")
    await open_items.close(user_id, ref, PendingActionStatus.CANCELLED)
    return Plan(reply=_text(open_items.DROPPED), tool="drop")


async def _check_answer(user_id: uuid.UUID, item: PendingAgentAction, code: str, request: str,  # noqa: PLR0913 - one shape for every kind
                        config: RunnableConfig, message: str) -> Plan:
    return await _after_check(user_id, item, code, config)


async def _pick_answer(user_id: uuid.UUID, item: PendingAgentAction, code: str, request: str,  # noqa: PLR0913 - one shape for every kind
                       config: RunnableConfig, message: str) -> Plan:
    """[Email to Ravi] on "Which one do you mean?": the saved message, read
    again with only that item waiting - so "yes" becomes its yes."""
    p = item.payload or {}
    saved = str(p.get("message") or "")
    refs = list(p.get("refs") or [])
    await open_items.close(user_id, pending.ref(item))
    index = pending.PICK_CODES.index(code) if code in pending.PICK_CODES else len(refs)
    target, why = await open_items.find_for_tap(user_id, refs[index]) if index < len(refs) else (None, open_items.NOT_OPEN)
    if target is None:
        return Plan(reply=_text(why))
    only = pending.as_items([target])
    decision = await router.decide(saved, [], only, user_id=user_id)
    if decision.decision not in ("answer", "modify"):
        return Plan(words=saved)                     # not an answer after all: the agent, with the message
    plan = await for_decision(decision, only, user_id, config, saved)
    plan.words = plan.words or saved
    return plan


_QUESTION_HANDLERS = {
    pending.CLARIFY_KIND: _clarify_answer, pending.PLAN_OFFER_KIND: _plan_offer_answer,
    pending.AWAITING_KIND: _details_answer, pending.REPLY_CHECK_KIND: _check_answer,
    pending.REPLY_PICK_KIND: _pick_answer,
}


async def _answer_item(user_id: uuid.UUID, item: PendingAgentAction, code: str, request: str,  # noqa: PLR0913 - the answer's parts
                       config: RunnableConfig, message: str = "") -> Plan:
    """An answer (typed or tapped) to one waiting item."""
    _count("answer", item.kind)
    handler = _QUESTION_HANDLERS.get(item.kind)
    if handler is not None:
        return await handler(user_id, item, code, request, config, message)
    if code == undo_send.UNDO_ANSWER:
        return await _undo(user_id, item, config)
    # A draft or a reminder question.
    ref = pending.ref(item)
    if code == "n":
        return Plan(reply=_from_tool(await drafts.cancel(config, ref)), tool="cancel_pending")
    return Plan(reply=_from_tool(await drafts.carry_out(config, ref, code)), tool="confirm_pending")


async def _ask_check(decision: Decision, items: Sequence[Item], user_id: uuid.UUID, message: str) -> Plan:
    """The router couldn't tell an answer from a new request: Wi asks, and
    keeps the message, so either button carries it on."""
    item = next((i for i in items if i.ref == decision.item), None)
    about = (item.text if item else "") or "what Wi asked"
    asked = await open_items.find(user_id, decision.item)
    question = str(((asked.payload or {}) if asked else {}).get("question") or about)
    ref = await open_items.open_item(user_id, pending.REPLY_CHECK_KIND, {
        "message": message, "item": decision.item, "answer": decision.answer, "request": decision.request,
        "about": about, "question": question})
    quoted = message if len(message) <= CHECK_QUOTE_CHARS else message[:CHECK_QUOTE_CHARS - 3] + "..."
    text = f'Just checking - is "{quoted}" your answer to this, or something new?\n\n{question}'
    return Plan(reply=_text(text, [open_items.button(ref, pending.FOR_THAT_ANSWER, _for_label(asked)),
                                   open_items.button(ref, pending.NEW_THING_ANSWER, "Something new")]), tool="check")


# The [It's for that] button names what it is for, so the choice is plain (titles: 20 characters at most).
_FOR_TOOL = {"draft_send_email": "For the email", "draft_reply_email": "For the email", "draft_create_event": "For the event",
             "draft_update_event": "For the event", "search_food": "For the order"}
_FOR_KIND = {pending.CLARIFY_KIND: "It's my answer", pending.PLAN_OFFER_KIND: "Yes, make a plan",
             "send_email": "For the email", "create_event": "For the event"}


def _for_label(asked: PendingAgentAction | None) -> str:
    if asked is None:
        return "It's for that"
    tool = str((asked.payload or {}).get("tool") or "")
    return _FOR_TOOL.get(tool) or _FOR_KIND.get(asked.kind) or "It's for that"


async def _after_check(user_id: uuid.UUID, check: PendingAgentAction, code: str, config: RunnableConfig) -> Plan:
    """[It's for that]: the saved message answers the item it was checked
    against. [Something new]: the saved message, as a new request."""
    p = check.payload or {}
    message = str(p.get("message") or "")
    await open_items.close(user_id, pending.ref(check))
    if code == pending.NEW_THING_ANSWER:
        return Plan(words=message)
    # It may have timed out while they decided: the button names it, so it reopens (find_for_tap).
    target, why = await open_items.find_for_tap(user_id, str(p.get("item") or ""))
    if target is None:
        return Plan(reply=_text(why))
    plan = await _answer_item(user_id, target, str(p.get("answer") or ""), str(p.get("request") or ""), config, message)
    plan.words = plan.words or message
    return plan


async def _show_again(user_id: uuid.UUID, ref: str) -> Plan:
    """"Show me the draft again": the named item, else the newest one."""
    item = await open_items.find(user_id, ref) if ref else None
    if item is None:
        async with db_manager.session() as session:
            live = await pending.live_items(session, user_id)
        item = live[0] if live else None
    if item is None:
        return Plan(reply=_text(open_items.NOTHING_TO_REPEAT), tool="repeat")
    text, buttons = await open_items.show_again(user_id, item)
    return Plan(reply=_text(text, buttons), tool="repeat")


async def _undo(user_id: uuid.UUID, item: PendingAgentAction, config: RunnableConfig) -> Plan:
    """[Undo]: an event added at once is removed; an email on its way isn't sent."""
    ref = pending.ref(item)
    if item.kind in pending.UNDO_KINDS:
        return Plan(reply=_from_tool(await drafts.undo_added(config, ref)), tool=item.kind)
    return Plan(reply=_text(await undo_send.undo(user_id, ref)), tool="undo_send")


async def for_tap(user_id: uuid.UUID, ref: str, code: str, config: RunnableConfig) -> Plan:
    """A button carrying its item's id: straight to that item - no matching,
    no guessing."""
    words = TAP_WORDS.get(code, code)
    item, why = await open_items.find_for_tap(user_id, ref)
    if item is None:
        return Plan(reply=_text(why), words=words)
    if code == open_items.RESUME and item.kind in open_items.PARKABLE:
        text, buttons = await open_items.ask_again(user_id, item)
        return Plan(reply=_text(text, buttons), words=words)
    if code == open_items.DROP:
        await open_items.close(user_id, ref, PendingActionStatus.CANCELLED)
        return Plan(reply=_text(open_items.DROPPED), tool="drop", words=words)
    plan = await _answer_item(user_id, item, code, "", config)
    plan.words = plan.words or words              # [It's for that] / [Something new] carry the saved message
    return plan


_PICK_PREFIXES = ("an ", "a ", "the ")


def _pick_title(item: Item) -> str:
    """A waiting item named in 20 characters, for its button."""
    text = item.text
    for prefix in _PICK_PREFIXES:
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
            break
    text = text[:1].upper() + text[1:]
    return text if len(text) <= open_items.TITLE_MAX else text[:open_items.TITLE_MAX - 1] + "…"


async def _ask_which(items: Sequence[Item], user_id: uuid.UUID, message: str) -> Plan:
    """"Which one do you mean?" - the list, and a button for each of the
    newest three; the message is kept, so a tap carries it on."""
    shown = [i for i in items if i.ref][:len(pending.PICK_CODES)]
    if not shown or not message.strip():
        return Plan(reply=_text(which_one(items)), tool="which")
    ref = await open_items.open_item(user_id, pending.REPLY_PICK_KIND, {
        "message": message, "refs": [i.ref for i in shown], "listed": "; ".join(i.text for i in shown)})
    buttons = [open_items.button(ref, code, _pick_title(i)) for code, i in zip(pending.PICK_CODES, shown, strict=False)]
    return Plan(reply=_text(which_one(items), buttons), tool="which")


async def _not_an_answer(decision: Decision, items: Sequence[Item], user_id: uuid.UUID, message: str) -> Plan:
    """Everything but an answer: a reply in code, or the agent (new, modify)."""
    if decision.decision == "which":
        return await _ask_which(items, user_id, message)
    if decision.decision == "check":
        return await _ask_check(decision, items, user_id, message)
    if decision.decision == "repeat":
        return await _show_again(user_id, decision.item)
    if decision.decision == "ack":
        return Plan(reply=_text(decision.reply or ACK), tool="ack")
    if decision.decision == "rubbish":
        return Plan(reply=_text(RUBBISH), tool="rubbish")
    if decision.decision == "modify":
        return Plan(replaces=decision.item)
    return Plan()


async def for_decision(decision: Decision, items: Sequence[Item], user_id: uuid.UUID, config: RunnableConfig,
                       message: str = "") -> Plan:
    """A typed message, as the router read it."""
    if decision.decision != "answer":
        _count(decision.decision)
        return await _not_an_answer(decision, items, user_id, message)
    item = await open_items.find(user_id, decision.item)
    if item is None:
        _count("gone")
        return Plan()
    if not decision.more and decision.answer == pending.DETAILS_ANSWER and second_look.applies(item):
        # Free text (an email's text): could just as well be a question for Wi (W-020).
        seen = await second_look.verdict(message, item, user_id=user_id)
        if seen == second_look.REQUEST:
            _count("second_look_new", item.kind)
            return Plan()                       # a new request; the email keeps waiting
        if seen == second_look.UNSURE:
            _count("second_look_check", item.kind)
            return await _ask_check(replace(decision, decision="check"), items, user_id, message)
    plan = await _answer_item(user_id, item, decision.answer, decision.request, config, message)
    plan.rest = decision.rest
    # "Yes send it, and tomorrow for the reminder": each other item it answers, in order.
    for also in decision.more:
        other = await open_items.find(user_id, also.item)
        if other is None:
            _count("gone")
            continue
        plan.more.append(await _answer_item(user_id, other, also.answer, also.request, config, message))
    return plan
