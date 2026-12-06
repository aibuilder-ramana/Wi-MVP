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
    which item?                                       "Which one do you mean?" listing them
    show it again                                     the item once more, with its buttons
    thanks, ok, hi                                    a short reply
    rubbish                                           "Sorry, I didn't get that..."
    a change to a draft, a new request                the agent, with the message as it is
"""
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.runnables import RunnableConfig

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_super_root import telemetry
from wi_super_root.agent import clarify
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
}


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


async def _answer_item(user_id: uuid.UUID, item: PendingAgentAction, code: str, request: str,  # noqa: PLR0913 - the answer's parts
                       config: RunnableConfig, message: str = "") -> Plan:
    """An answer (typed or tapped) to one waiting item."""
    ref, payload = pending.ref(item), item.payload or {}
    _count("answer", item.kind)
    if item.kind == pending.CLARIFY_KIND:
        if code in (pending.DETAILS_ANSWER, pending.JUST_SUGGEST_ANSWER):
            await open_items.close(user_id, ref)
            details = JUST_SUGGEST_DETAILS if code == pending.JUST_SUGGEST_ANSWER else ""
            return Plan(answer=request or str(payload.get("request") or ""), details=details)
        await open_items.close(user_id, ref, PendingActionStatus.CANCELLED)
        return Plan(reply=_text(open_items.DROPPED), tool="drop")
    if item.kind == pending.PLAN_OFFER_KIND:
        await open_items.close(user_id, ref)
        if code == pending.MAKE_PLAN_ANSWER:
            return Plan(answer=str(payload.get("question") or request), make_plan=True)
        return Plan(reply=_text(open_items.NO_PLAN), tool="no_plan")
    if item.kind == pending.AWAITING_KIND:
        if code == pending.DETAILS_ANSWER:
            finished = await clarify.answer(user_id, payload, message, config)
            if finished is not None:
                return Plan(reply=_from_tool(finished), tool=str(payload.get("tool") or "details"))
            return Plan(note=Decision("answer", ref, code, pending.describe(item)).note() or "")
        await open_items.close(user_id, ref, PendingActionStatus.CANCELLED)
        return Plan(reply=_text(open_items.DROPPED), tool="drop")
    if code == undo_send.UNDO_ANSWER:
        return await _undo(user_id, item, config)
    # A draft or a reminder question.
    if code == "n":
        return Plan(reply=_from_tool(await drafts.cancel(config, ref)), tool="cancel_pending")
    return Plan(reply=_from_tool(await drafts.carry_out(config, ref, code)), tool="confirm_pending")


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
    if item.kind == pending.UNDO_EVENT_KIND:
        return Plan(reply=_from_tool(await drafts.undo_added(config, ref)), tool="undo_event")
    return Plan(reply=_text(await undo_send.undo(user_id, ref)), tool="undo_send")


async def for_tap(user_id: uuid.UUID, ref: str, code: str, config: RunnableConfig) -> Plan:
    """A button carrying its item's id: straight to that item - no matching,
    no guessing."""
    words = TAP_WORDS.get(code, code)
    item = await open_items.find(user_id, ref)
    if item is None:
        return Plan(reply=_text(open_items.NOT_OPEN), words=words)
    if code == open_items.RESUME and item.kind in open_items.PARKABLE:
        text, buttons = await open_items.ask_again(user_id, item)
        return Plan(reply=_text(text, buttons), words=words)
    if code == open_items.DROP:
        await open_items.close(user_id, ref, PendingActionStatus.CANCELLED)
        return Plan(reply=_text(open_items.DROPPED), tool="drop", words=words)
    plan = await _answer_item(user_id, item, code, "", config)
    plan.words = words
    return plan


async def for_decision(decision: Decision, items: Sequence[Item], user_id: uuid.UUID, config: RunnableConfig,
                       message: str = "") -> Plan:
    """A typed message, as the router read it."""
    if decision.decision == "which":
        _count("which")
        return Plan(reply=_text(which_one(items)), tool="which")
    if decision.decision == "repeat":
        _count("repeat")
        return await _show_again(user_id, decision.item)
    if decision.decision == "ack":
        _count("ack")
        return Plan(reply=_text(decision.reply or ACK), tool="ack")
    if decision.decision == "rubbish":
        _count("rubbish")
        return Plan(reply=_text(RUBBISH), tool="rubbish")
    if decision.decision == "modify":
        _count("modify")
        return Plan(replaces=decision.item)
    if decision.decision != "answer":
        _count(decision.decision)
        return Plan()
    item = await open_items.find(user_id, decision.item)
    if item is None:
        _count("gone")
        return Plan()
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
