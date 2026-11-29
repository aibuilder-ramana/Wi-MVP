"""Graph assembly and the one public entry point - ainvoke_agent(). Plain
async function, callable directly from a script with no FastAPI/webhook
dependency (see wi_consumers/wi_rag/wi_rag_testing/real_user_data/test_agent.py).

Conversation memory: the graph is compiled with the Postgres checkpointer
(memory/thread.py), keyed by thread_id=str(user_id) - NOT the channel
address (from_number) - so the same account's history is one continuous
thread no matter which channel a message arrives on (WhatsApp today;
iMessage/ChatGPT/the Wi app later all resolve to the same user_id before
calling here). See memory/thread.py's docstring for why this was added.
get_agent_graph() can only be called after init_checkpointer() has run
(app startup).

Confirm/cancel detection: whether a message means "go ahead" or "drop
it" relative to a pending draft is NOT decided by keyword-matching this
prompt - confirmed live that a hardcoded example-word list here ("yes",
"confirm", "go ahead"...) missed real phrasing ("book it") and still let
the model re-draft instead of confirming on unambiguous language. Fixed
by moving that judgment into its own dedicated, structured classifier
call (drafts/confirm.py) that runs once per turn,
BEFORE this prompt is even used, whenever exactly one draft is pending -
see ainvoke_agent below. Its verdict gets folded into the human message
itself as a bracketed note; this prompt just has to trust and act on
that note when present, not re-derive the judgment itself from examples.
"""
import asyncio
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timezone
from typing import Any, List, Optional
from zoneinfo import ZoneInfo

from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import create_react_agent

from llm_gateway.budget import usage_metadata
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.utils.whatsapp_style import WHATSAPP_STYLE
from wi_super_root.agent.llm import build_chat_model
from wi_super_root.agent.memory import context as memory_context
from wi_super_root.agent.memory import messages as thread_messages
from wi_super_root.agent.memory import store as memory_store
from wi_super_root.agent.memory.thread import (
    INTERRUPTED_RESULT,
    get_checkpointer,
    repair_interrupted_turn,
    unanswered_tool_calls,
)
from wi_super_root.agent.state import AgentState
from wi_super_root.agent.tools import ALL_TOOLS, BASE_TOOLS
from wi_super_root.agent.tools.answers.get_answer_tool import RESEARCH_ARTIFACT_KIND
from wi_super_root.agent.tools.drafts.confirm import classify_pending_reply
from wi_super_root.agent.tools.drafts.pending import describe_single_pending_action
from wi_super_root.agent.tools.reminders.reminders_tool import REMINDER_ARTIFACT_KIND
from wi_super_root.agent.tools.user import profile as user_profile
from wi_super_root.agent.tools.user.connections.google import CONNECT_ARTIFACT_KIND
from wi_super_root.agent.tools.user.linkedin_tool import LINKEDIN_ARTIFACT_KIND
from wi_super_root.agent.tools.user.timezone import resolve_timezone
from wi_super_root.clarify import router as research_turn
from wi_super_root.config import get_settings as get_agent_settings
from wi_super_root.telemetry import ToolMetricsCallback
from wi_super_root.whatsapp.formatting import without_emoji
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

_BASE_PROMPT = """You are Wi, a personal WhatsApp assistant with tools. Use:
- connect_account when the user explicitly asks to connect/link/set up/reconnect an account or integration ("connect my google", "link gmail", "connect outlook") - as opposed to a question that merely needs a connection, which the relevant tool below already handles on its own by replying with a connect link inline.
- search_emails for anything about the user's Gmail with a filter - a sender, a topic, a date range ("is there an email from ramana", "anything about the invoice", "emails from amazon last week"). This searches live, directly against Gmail, always current.
- get_upcoming_events / get_recent_emails for live "what's happening right now" questions with NO filter at all - these just list what's there.
- draft_send_email / draft_create_event to prepare a write action, or to CHANGE a detail of a draft you haven't sent/created yet (e.g. "change the time to 3pm" - just call the draft tool again with the corrected fields, don't ask the user to restate the whole thing).
- draft_update_event / draft_delete_event when the user means something already ON their calendar, not a new draft - "move my 3pm to 4pm", "rename the dentist appointment", "cancel my 3pm", "delete the standup". They take event_query (free text identifying which event - title words, attendee, location; NOT an ID) and look it up live, so you never need to find or pass an event ID yourself; if more than one upcoming event matches, the tool tells you to ask the user which one instead of guessing.
- draft_reply_email to answer an email the user received, inside its thread ("reply to Ravi saying approved") - not draft_send_email, which starts a new email. It shows the user exactly what will be sent; confirm_pending / cancel_pending then send or drop it.
- about_me for questions about the user themselves - what you know about them, their email or number on file, which Google account is connected, what their LinkedIn says, their invite code. Answer only what they asked.
- remember when the user asks you to remember something about them, or states a lasting preference or rule for how you should treat them ("remember I'm vegetarian", "always reply in Hindi"); forget when they ask you to forget something you remember (it waits for their yes, then confirm_pending / cancel_pending). "What do you remember about me" is about_me.
- set_timezone when the user tells you where they are or asks to change their time zone ("I'm in London now").
- set_location when the user tells you where they live or are based ("I live in HSR Layout, Bangalore", "we moved to Pune"), or answers your question about it - area, city and country only. Their time zone may need set_timezone too.
- find_free_slots for "when am I free" / "find me an hour this week" - read-only, the user's own calendar only; offer the times, and use draft_create_event if they pick one.
- draft_respond_to_invite to accept, decline or say maybe to an invite someone else sent ("accept the design review", "decline Friday's sync").
- confirm_pending to actually go ahead with the draft waiting for the user's yes (an email or reply, a calendar event, change, deletion or invite answer, a food order), cancel_pending to drop it. Both act on whatever is waiting; if more than one thing is, they tell you to ask which one. A message may arrive with a bracketed note like "[Pending-action classifier: CONFIRM]" or "[...: CANCEL]" prepended to it - that's a dedicated classifier's verdict on what the message means relative to the pending draft, computed before you ever see it. Trust it and call the matching tool immediately; don't re-ask the user or re-draft just because the wording underneath the note doesn't match some example you'd expect. When there's no such note, use your own judgment the same way you would for anything else.
- get_answer for any question that needs information or advice - facts, news, prices, recommendations, plans, what to do, which to choose, and anything about health, money, legal or safety matters. Don't answer those from your own knowledge: call get_answer, which decides how deep to research. Pass the complete question (with what they answered if Wi asked them first) and, in details, what should shape the answer: the "details they gave" / "not given" note if there is one, and anything you looked up first. If the question involves the user's own data - an email, an event, an order - look that up first with the right tool. Wi decides how deep to go: if it returns a finished answer with steps and sources, it goes to the user exactly as returned - call it last, on its own, and add nothing; otherwise answer from what it returned.
- career_context before answering any career/profession-related question about the user's OWN background (work history, job search, resume, professional advice for themselves - "I need career advice", "need professional advice") - this covers that question by default. If LinkedIn info is already on file, the tool hands it back as information for you to answer with (you're not done after calling it - go on to actually answer). If nothing's on file yet, it sends a connect prompt directly as its own message - that's already the full reply for this turn, add nothing else.
- connect_linkedin when the user shares/pastes a LinkedIn profile URL (linkedin.com/in/...), whether or not you asked for it.
- search_food / get_food_menu to find real Swiggy restaurants/dishes and see what's actually orderable - read-only, no money spent. add_to_food_cart puts items in the real Swiggy cart (still no money spent); draft_place_food_order then reviews the cart total and asks the user to confirm before confirm_pending actually places the real order. track_my_food_order checks the status of an order already placed.

You see this WhatsApp number's earlier messages in this same conversation - use them to resolve "it"/"that"/"the one from before" against what was actually said or drafted earlier, rather than asking the user to repeat themselves. If a confirm/cancel tool replies that there's nothing pending of its kind but asks whether you meant the OTHER pending draft instead, call that other tool next, in this same turn - don't just relay its message back to the user as a dead end.

Be concise - this is a WhatsApp reply, not an essay. Never fabricate information not returned by a tool.

""" + WHATSAPP_STYLE + "\n"

# Only an allowlisted number is given the manage_reminders tool, and with it this
# text (see get_agent_graph). Everyone else gets _BASE_PROMPT, byte-for-byte
# the prompt the agent had before reminders existed.
_REMINDERS_BULLET = """- manage_reminders for reminders: "remind me to...", "nudge me", "don't let me forget", and managing existing reminders - list them ("what reminders do I have"), move/change, snooze, done/got it, skip, cancel ("cancel 3" after a list), undo, and reminder settings ("stop messaging me", time zone, hide reminder text). Put the user's own words in when_text/target_text - never work out a date or time yourself. Use it - not draft_create_event - for "remind me about the dentist Tuesday 3pm"; use draft_create_event only when the user asks to put something on their calendar, schedule/book a meeting, or invite people. "What reminders do I have" is manage_reminders (list); "what's on my calendar / coming up" is get_upcoming_events. manage_reminders' reply goes to the user exactly as returned: call it on its own (not alongside another tool), once per reminder, and add nothing after it. If manage_reminders just asked the user a question (their time zone, permission to message them, "this one or all future?") and their next message answers it, call manage_reminders again: action=settings with when_text set to their answer for a time zone, otherwise action=confirm (yes) or decline (no). Use confirm/decline only when the message itself is a yes/no; anything else is a new request even if you asked a question earlier (they may have answered it by tapping a button).
"""
_REMINDERS_PENDING_NOTE = ''' (A pending "reminder question" is answered with manage_reminders confirm/decline, not confirm_pending/cancel_pending.)'''
_SEARCH_BULLET = "- get_answer for any question"
_PENDING_ANCHOR = "as a dead end."


def build_system_prompt(include_reminders: bool) -> str:
    if not include_reminders:
        return _BASE_PROMPT
    if _SEARCH_BULLET not in _BASE_PROMPT or _PENDING_ANCHOR not in _BASE_PROMPT:
        raise RuntimeError("nudges prompt anchors missing from the base system prompt")
    prompt = _BASE_PROMPT.replace(_SEARCH_BULLET, _REMINDERS_BULLET + _SEARCH_BULLET, 1)
    return prompt.replace(_PENDING_ANCHOR, _PENDING_ANCHOR + _REMINDERS_PENDING_NOTE, 1)


logger = logging.getLogger("wi_super_root.agent.graph")

# What create_react_agent builds (its own return type).
AgentGraph = CompiledStateGraph[Any, None, Any, Any]

_graphs: dict[bool, AgentGraph] = {}


def with_current_date(system_prompt: str, now: datetime | None = None, tz_name: str | None = None) -> str:
    """The prompt plus today's date and time in the user's own time zone. The
    model has no clock: asked about "Diwali" in 2026 it answered with 2023's
    date, and without the zone it read "4pm" as 4pm UTC. Kept out of
    build_system_prompt, whose text is pinned byte-for-byte for numbers
    without reminders."""
    now = now or datetime.now(UTC)
    if tz_name:
        local = now.astimezone(ZoneInfo(tz_name))
        offset = local.strftime("%z")
        offset = f"{offset[:3]}:{offset[3:]}"
        when = (
            f"Today's date is {local:%A, %B} {local.day}, {local.year}, and it is {local:%H:%M} in the user's "
            f"time zone, {tz_name} (UTC{offset}). Read every date and time the user gives (\"4pm\", \"tomorrow\", "
            f"\"next Monday\") in that zone, and write event times with the {offset} offset unless they name "
            "another place."
        )
    else:
        when = (
            f"Today's date is {now:%A, %B} {now.day}, {now.year} (UTC). The user's time zone is unknown: before "
            "creating, moving or finding a time of day, ask which city they're in and save it with set_timezone."
        )
    return (
        f"{system_prompt}\n\n{when} Use it for anything date-sensitive (holidays, deadlines, 'this year', "
        "'next week'); never answer with a past year's dates as if they were upcoming."
    )


def about_the_user(profile_text: str | None) -> str:
    """What Wi knows about the user, for every answer. Asking where they
    live is the clarify step's job (clarify/readiness.py), not the agent's."""
    if profile_text:
        return (f"\n\nAbout the user:\n{profile_text}\nUse this to fit every answer to them (their city for "
                "anything local, their work for career questions) unless they name something else.")
    return ("\n\nWhere the user lives is unknown: don't guess it. If they say their area and city, save it "
            "with set_location.")


def remembered(recall: memory_store.Recall) -> str:
    """What the user asked Wi to remember, for every answer (layer 1: the
    profile and directives always; layer 2: only the facts that match this
    message). "" when there is nothing."""
    if not recall.always and not recall.facts:
        return ""
    more = (" You remember more than this; for \"what do you remember about me\" call about_me."
            if recall.has_more else "")
    return (f"\n\nWhat the user asked you to remember (their own words, saved with remember):\n{recall.text()}\n"
            "Follow their directives in every reply, and use the rest where it matters, without repeating it back "
            f"to them unasked.{more}")


def _prompt_with_date(include_reminders: bool) -> Callable[[AgentState], list[AnyMessage]]:
    base = build_system_prompt(include_reminders)

    def prompt(state: AgentState) -> list[AnyMessage]:
        text = (with_current_date(base, tz_name=state.get("timezone")) + about_the_user(state.get("profile"))
                + (state.get("memory") or ""))
        # The last turns, not the whole thread (agent/memory/context.py).
        return [SystemMessage(content=text), *memory_context.agent_window(state["messages"])]

    return prompt


def build_agent_graph(include_reminders: bool = False) -> AgentGraph:
    """include_reminders=False is the agent exactly as it was before reminders
    existed (same tools, same prompt). True adds manage_reminders and its
    prompt text - used only for numbers allowed to use reminders."""
    tools = ALL_TOOLS if include_reminders else BASE_TOOLS
    return create_react_agent(
        build_chat_model(), tools, state_schema=AgentState, prompt=_prompt_with_date(include_reminders),
        checkpointer=get_checkpointer(),
    )


def get_agent_graph(include_reminders: bool = False) -> AgentGraph:
    if include_reminders not in _graphs:
        _graphs[include_reminders] = build_agent_graph(include_reminders)
    return _graphs[include_reminders]


def _text_of(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # provider content blocks
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content)


_VERBATIM_ARTIFACT_KINDS = {REMINDER_ARTIFACT_KIND, LINKEDIN_ARTIFACT_KIND, CONNECT_ARTIFACT_KIND, RESEARCH_ARTIFACT_KIND}


def reply_from_result(result: dict[str, Any]) -> AgentReply:
    """Turns a finished graph run into what gets sent. A reply a tool
    produced as an artifact (manage_reminders, career_context's connect-
    prompt branch) is used VERBATIM, in order, from this turn only - the
    checkpointer keeps earlier turns in the same message list, so
    anything before this turn's HumanMessage is ignored - and the
    model's own subsequent text is discarded entirely, even if the
    artifact's own text is empty (meaning "send nothing": the tool
    already sent something directly, e.g. a WhatsApp template - confirmed
    live 2026-11-01 that without this, the model still generates its own
    extra message on top, since "relay exactly as returned" alone isn't
    reliable enough to stop it). With no such artifact anywhere in this
    turn, it's the model's final message, as before.
    """
    messages: list[BaseMessage] = result["messages"]
    start = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1) + 1
    outbound: list[OutboundMessage] = []
    found_verbatim_artifact = False
    for message in messages[start:]:
        artifact = getattr(message, "artifact", None) if isinstance(message, ToolMessage) else None
        if isinstance(artifact, dict) and artifact.get("kind") in _VERBATIM_ARTIFACT_KINDS:
            found_verbatim_artifact = True
            if artifact.get("text"):
                outbound.append(OutboundMessage(
                    text=artifact["text"],
                    buttons=[{"id": b["id"], "title": b["title"]} for b in artifact.get("buttons", [])],
                ))
    if found_verbatim_artifact:
        return AgentReply(outbound)
    return AgentReply.from_text(without_emoji(_text_of(messages[-1].content)))   # the model's own words


async def _repair(graph: Any, user_id: uuid.UUID) -> None:
    """repair_interrupted_turn, never raising: a failed check leaves the
    turn as it would have been without it."""
    try:
        await repair_interrupted_turn(graph, str(user_id), turn_timeout_seconds=get_agent_settings().agent.turn_timeout_seconds)
    except Exception:
        logger.warning("could not check the thread for an interrupted turn", exc_info=True)


async def ainvoke_agent(
    user_id: uuid.UUID, from_number: str, question: str, inbound_message_id: str | None = None,
) -> AgentReply:
    # Only an allowlisted number gets the reminder tool and prompt; everyone
    # else is served by the unchanged agent (see FeatureFlags in
    # wi_common.config).
    include_reminders = get_data_access_settings().feature_flags.nudges_enabled_for(from_number)
    graph = get_agent_graph(include_reminders)
    # A run the last process didn't finish (a restart mid-tool) left a tool
    # call without a result; the model would refuse the whole thread.
    await _repair(graph, user_id)

    # Run the dedicated confirm/cancel classifier BEFORE the main agent
    # sees this message, only when exactly one draft is pending (see
    # this module's docstring for why - never on every turn, since most
    # turns have nothing pending and the DB lookup/extra LLM call would
    # be pure waste). CONFIRM/CANCEL get folded into the message as a
    # note the system prompt is told to trust; MODIFY/UNRELATED leave
    # the message untouched - the main agent handles those the way it
    # already did (drafting a change, or just answering normally).
    pending_description = await describe_single_pending_action(user_id)
    content = question
    label = None
    if pending_description is not None:
        label = await classify_pending_reply(question, pending_description, user_id=user_id)
        if label in ("CONFIRM", "CANCEL"):
            content = f"[Pending-action classifier: {label}] {question}"

    # thread_id=str(user_id), not from_number - this is what makes the
    # account's history persist as one thread across separate webhook
    # calls AND across channels (memory/thread.py). from_number is still
    # passed through in state/config for logging/tools, but no tool
    # reads it today (confirmed) - it's not used for history lookup.
    # The user's own time zone (what they set > Google Calendar > phone
    # country), so "4pm" and "tomorrow" mean their local time.
    tz_name, _ = await resolve_timezone(user_id, from_number)
    # Where they live, their work: for the prompt, readiness and research.
    profile = await user_profile.load(user_id, tz_name)
    # What they asked Wi to remember: the profile and directives, and the
    # facts that match this message (agent/memory/store.py).
    recall = await memory_store.recall(user_id, memory_context.user_text(question))

    # Ask first when details are missing (clarify/router.py); otherwise
    # the agent gets the message, with the details note if there is one.
    # Not for a reply to a pending draft.
    if label not in ("CONFIRM", "CANCEL", "MODIFY"):
        known = "\n".join(part for part in (profile.text(), recall.text()) if part)
        decision = await research_turn.handle(graph, user_id, from_number, question, known)
        if decision.reply is not None:
            return decision.reply
        if decision.note:
            content = f"{decision.note} {content}"

    result = await graph.ainvoke(
        # Stamped with the time it arrived, so chat retention knows its age (messages.py).
        {"messages": [thread_messages.user_message(content)], "user_id": user_id, "from_number": from_number, "timezone": tz_name,
         "profile": profile.text(), "memory": remembered(recall)},
        config=_run_config(user_id, from_number, inbound_message_id),
    )
    return reply_from_result(result)


def _run_config(user_id: uuid.UUID, from_number: str, inbound_message_id: str | None) -> RunnableConfig:
    return {
        "configurable": {
            "user_id": user_id, "from_number": from_number, "thread_id": str(user_id),
            # Meta's id for this inbound message - tools that must not act
            # twice on a redelivered webhook (manage_reminders) key off it.
            "inbound_message_id": inbound_message_id,
        },
        # Every model call in this run is attributed to this user
        # (llm_gateway.budget.BudgetCallback reads it).
        "metadata": usage_metadata(LLMUsage(Feature.AGENT_REPLY, user_id)),
        "callbacks": [ToolMetricsCallback()],
    }


# Never run twice on a resume: a restart may have cut it off after the real
# write (the email sent, the order placed) but before the result was saved.
# It gets the interrupted result instead, which tells the model to check.
_NOT_REPEATED_ON_RESUME = frozenset({"confirm_pending"})


async def resume_interrupted_run(user_id: uuid.UUID, from_number: str, inbound_message_id: str | None) -> AgentReply | None:
    """Continues the account's run from its last checkpoint when a restart
    stopped it partway (whatsapp/recovery.py). None when there is nothing to
    continue: the turn never reached the agent, or the run had finished.

    Pending tools run again from the saved state - reads, drafts and
    manage_reminders (which keys its writes off inbound_message_id) are
    safe to repeat - except _NOT_REPEATED_ON_RESUME."""
    include_reminders = get_data_access_settings().feature_flags.nudges_enabled_for(from_number)
    graph = get_agent_graph(include_reminders)
    config = _run_config(user_id, from_number, inbound_message_id)
    snapshot = await graph.aget_state(config)
    if not snapshot.next:
        return None
    messages = list((snapshot.values or {}).get("messages") or [])
    pending = unanswered_tool_calls(messages)
    if any(call.get("name") in _NOT_REPEATED_ON_RESUME for call in pending):
        await graph.aupdate_state(config, {"messages": [
            ToolMessage(INTERRUPTED_RESULT, tool_call_id=str(call["id"]), name=str(call.get("name") or ""), status="error")
            for call in pending
        ]}, as_node="tools")
    return reply_from_result(await graph.ainvoke(None, config=config))


_HISTORY_WRITE_TIMEOUT_SECONDS = 5.0


async def record_assistant_message(user_id: uuid.UUID, from_number: str, text: str) -> None:
    """Adds a message the agent did not write - the reply to a button tap,
    which is handled outside the graph - to the account's thread.

    Without it the thread still ends on the reminder question the tap just
    answered ("Can I message you here? Yes / No"), and the model reads the
    user's NEXT message as the answer to it: measured against gpt-4o, "what
    reminders do I have" went out as confirm 3 times in 6. Recording the tap's
    outcome removes the stale question (0 of 48 misrouted).

    Best effort: a failure here must never affect the tap that was handled."""
    include_reminders = get_data_access_settings().feature_flags.nudges_enabled_for(from_number)
    try:
        graph = get_agent_graph(include_reminders)
        await _repair(graph, user_id)
        await asyncio.wait_for(
            graph.aupdate_state(
                {"configurable": {"thread_id": str(user_id)}}, {"messages": [thread_messages.assistant_message(text)]},
            ),
            _HISTORY_WRITE_TIMEOUT_SECONDS,
        )
    except Exception:
        logger.warning("could not record a tap reply in the agent thread", exc_info=True)
