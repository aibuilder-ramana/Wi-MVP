"""Graph assembly and the one public entry point - ainvoke_agent(). Plain
async function, callable directly from a script with no FastAPI/webhook
dependency (see wi_consumers/wi_rag/wi_rag_testing/real_user_data/test_agent.py).

Conversation memory: the graph is compiled with the Postgres checkpointer
(memory/chat/checkpoints.py), keyed by thread_id=str(user_id) - NOT the channel
address (from_number) - so the same account's history is one continuous
thread no matter which channel a message arrives on (WhatsApp today;
iMessage/ChatGPT/the Wi app later all resolve to the same user_id before
calling here). See memory/chat/checkpoints.py's docstring for why this was added.
get_agent_graph() can only be called after init_checkpointer() has run
(app startup).

Confirm/cancel detection: whether a message means "go ahead" or "drop
it" relative to a pending draft is NOT decided by keyword-matching this
prompt - confirmed live that a hardcoded example-word list here ("yes",
"confirm", "go ahead"...) missed real phrasing ("book it") and still let
the model re-draft instead of confirming on unambiguous language. Fixed
by moving that judgment into its own dedicated, structured classifier
call (reply/router.py) that runs once per turn,
BEFORE this prompt is even used, whenever exactly one draft is pending -
see ainvoke_agent below. Its verdict gets folded into the human message
itself as a bracketed note; this prompt just has to trust and act on
that note when present, not re-derive the judgment itself from examples.
"""
import asyncio
import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable, RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import create_react_agent

from llm_gateway.budget import usage_metadata
from llm_gateway.usage import Feature, LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.google.oauth import token_scope
from wi_meta import ReplyButton
from wi_super_root import telemetry as agent_telemetry
from wi_super_root.agent.answers import plan as answer_buttons
from wi_super_root.agent.answers import run as answers
from wi_super_root.agent.answers.run import ANSWER_ARTIFACT_KIND, RESEARCH_ARTIFACT_KIND
from wi_super_root.agent.clarify.missing_details import TOOL_QUESTION_KIND
from wi_super_root.agent.clarify.question import CLARIFY_ARTIFACT_KIND
from wi_super_root.agent.connections.google import CONNECT_ARTIFACT_KIND, UNAVAILABLE_ARTIFACT_KIND
from wi_super_root.agent.connections.linkedin_tool import LINKEDIN_ARTIFACT_KIND
from wi_super_root.agent.llm import build_chat_model
from wi_super_root.agent.memory import extraction as memory_extraction
from wi_super_root.agent.memory import user_attributes as user_identity
from wi_super_root.agent.memory import user_memories as user_memory
from wi_super_root.agent.memory import user_preferences as user_preferences
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.memory.chat.checkpoints import (
    INTERRUPTED_RESULT,
    get_checkpointer,
    repair_interrupted_turn,
    unanswered_tool_calls,
)
from wi_super_root.agent.memory.chat.threads import thread_id_for
from wi_super_root.agent.memory.user_attributes import resolve_timezone
from wi_super_root.agent.reply import handle as reply_handle
from wi_super_root.agent.reply import router
from wi_super_root.agent.state import AgentState
from wi_super_root.agent.system_prompt import (
    TURN_CONTEXT_RULE,
    build_system_prompt,
    build_visitor_prompt,
    now_text,
    time_rules,
)
from wi_super_root.agent.tools import ALL_TOOLS, BASE_TOOLS, VISITOR_TOOLS
from wi_super_root.agent.tools.reminders.reminders_tool import REMINDER_ARTIFACT_KIND
from wi_super_root.agent.waiting import open_items
from wi_super_root.agent.waiting import store as pending
from wi_super_root.agent.waiting.drafts import DRAFT_ARTIFACT_KIND
from wi_super_root.agent.waiting.store import Item
from wi_super_root.config import get_settings as get_agent_settings
from wi_super_root.telemetry import ToolMetricsCallback
from wi_super_root.whatsapp.formatting import without_emoji
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

logger = logging.getLogger("wi_super_root.agent.graph")

# What create_react_agent builds (its own return type).
AgentGraph = CompiledStateGraph[Any, None, Any, Any]

_graphs: dict[tuple[bool, bool], AgentGraph] = {}


def reminders_on_for(from_number: str) -> bool:
    """Whether the agent gets the reminders tool. A website account with no
    WhatsApp number gets it too while reminders are on at all: the tool then
    tells them to add their number (reminders arrive on WhatsApp)."""
    flags = get_data_access_settings().feature_flags
    if not from_number:
        return bool(flags.nudges_plumbing_enabled and flags.nudges_enabled)
    return flags.nudges_enabled_for(from_number)


async def is_visitor(user_id: uuid.UUID) -> bool:
    """A website guest that hasn't signed up (wi_web_service/auth/guest.py):
    served by the visitor agent (VISITOR_TOOLS). Read from the account itself,
    so nothing the caller says can widen it. If the account can't be read the
    turn goes on as usual: the website reads the same row to let a guest in
    at all (api/chat.py), so a guest never gets this far without it."""
    try:
        async with db_manager.session() as session:
            user = await session.get(User, user_id)
    except Exception:
        logger.warning("could not read whether the account is a visitor", exc_info=True)
        return False
    # accounts.is_guest (accounts.py imports this module).
    return user is not None and bool((user.preferences or {}).get("guest"))


def _prompt_with_date(include_reminders: bool, visitor: bool = False) -> Callable[[AgentState], list[AnyMessage]]:
    base = build_visitor_prompt() if visitor else build_system_prompt(include_reminders)

    def prompt(state: AgentState) -> list[AnyMessage]:
        # 1-2: what never changes, then who the user is (changes rarely) - one system message.
        text = (f"{base}\n\n{TURN_CONTEXT_RULE}\n\n{time_rules(state.get('timezone'))}"
                + user_identity.prompt_section(state.get("profile")) + (state.get("memory") or ""))
        # 3: the conversation's last turns (agent/memory/chat/window.py), then 4: this
        # message's context, just before the user's latest message (5). Never stored.
        window = memory_context.agent_window(state["messages"])
        return [SystemMessage(content=text), *with_turn_context(window, turn_context(state))]

    return prompt


def turn_context(state: AgentState, now: datetime | None = None) -> str:
    """This message's context: the clock and what Wi recalled for it - both change every
    message, so they come after the conversation, never in the system message."""
    parts = [f"<now>{now_text(now, state.get('timezone'))}</now>"]
    if recalled := (state.get("recalled") or "").strip():
        parts.append(f"<recalled>\n{recalled}\n</recalled>")
    if waiting := (state.get("waiting") or "").strip():
        parts.append(f"<waiting>\n{waiting}\n</waiting>")
    return "<turn_context>\n" + "\n".join(parts) + "\n</turn_context>"


def with_turn_context(window: Sequence[AnyMessage], context: str) -> list[AnyMessage]:
    """`window` with the turn context just before the user's latest message (at the end if
    there is none), so everything before it reads the same on the next message."""
    messages = list(window)
    last_user = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=len(messages))
    return [*messages[:last_user], HumanMessage(content=context), *messages[last_user:]]


# How each provider says "you must call one of the tools". Anthropic's newest
# models refuse a forced tool choice, so there the first step stays free.
_FORCED_TOOL_CHOICE = {"openai": "required"}


def tool_ran_this_turn(messages: Sequence[BaseMessage]) -> bool:
    """A tool has already answered since the user's latest message."""
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return False
        if isinstance(message, ToolMessage):
            return True
    return False


def model_for_step(tools: Sequence[Any]) -> Callable[[Any, Any], Runnable[Any, BaseMessage]]:
    """The first step on a message must call a tool (gpt-4o picks which), so
    it can't answer from its own knowledge - live it sent a generic list for
    "want to prepare for system design" (2026-12-04). Later steps are free,
    to write the reply from what the tools returned."""
    model = build_chat_model()
    free = model.bind_tools(tools)
    cfg = get_agent_settings().agent
    choice = _FORCED_TOOL_CHOICE.get(cfg.provider)
    forced = model.bind_tools(tools, tool_choice=choice) if choice and cfg.require_tool_first else free

    def select(state: Any, runtime: Any) -> Runnable[Any, BaseMessage]:   # reads only state["messages"]
        return free if tool_ran_this_turn(state["messages"]) else forced

    return select


def build_agent_graph(include_reminders: bool = False, visitor: bool = False) -> AgentGraph:
    """include_reminders=False is the agent exactly as it was before reminders
    existed (same tools, same prompt). True adds manage_reminders and its
    prompt text - used only for numbers allowed to use reminders. visitor:
    a website guest - answers only (VISITOR_TOOLS), whatever include_reminders says."""
    tools = VISITOR_TOOLS if visitor else ALL_TOOLS if include_reminders else BASE_TOOLS
    return create_react_agent(
        model_for_step(tools), tools, state_schema=AgentState, prompt=_prompt_with_date(include_reminders, visitor),
        checkpointer=get_checkpointer(),
    )


def get_agent_graph(include_reminders: bool = False) -> AgentGraph:
    if (include_reminders, False) not in _graphs:
        _graphs[(include_reminders, False)] = build_agent_graph(include_reminders)
    return _graphs[(include_reminders, False)]


def get_visitor_graph() -> AgentGraph:
    """The agent for a visitor (is_visitor): VISITOR_TOOLS only. Same
    checkpointer and thread as every other graph, so signing up keeps the chat."""
    if (False, True) not in _graphs:
        _graphs[(False, True)] = build_agent_graph(visitor=True)
    return _graphs[(False, True)]


async def graph_for(user_id: uuid.UUID, include_reminders: bool) -> AgentGraph:
    """The agent that serves this account's turn."""
    return get_visitor_graph() if await is_visitor(user_id) else get_agent_graph(include_reminders)


def _text_of(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # provider content blocks
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content)


# What create_react_agent puts in place of a tool call once its steps run
# out (recursion_limit, from max_tool_rounds) - English, and not Wi's voice.
_LANGGRAPH_OUT_OF_STEPS = "Sorry, need more steps to process this request."
OUT_OF_STEPS_MESSAGE = (
    "That needed more steps than I can take in one go, so I stopped. "
    "Could you ask me one part at a time?"
)


def recursion_limit(max_tool_rounds: int) -> int:
    """LangGraph counts steps, not rounds: each round is the model's step
    plus the tools' step, then the model's answer and the step that ends
    the run. Measured on LangGraph 1.2: 2N+2 allows exactly N rounds and,
    past them, ends with _LANGGRAPH_OUT_OF_STEPS; an odd limit raises
    GraphRecursionError instead - the default of 25 did, so a runaway turn
    got "something went wrong"."""
    return 2 * max_tool_rounds + 2


_VERBATIM_ARTIFACT_KINDS = {
    REMINDER_ARTIFACT_KIND, LINKEDIN_ARTIFACT_KIND, CONNECT_ARTIFACT_KIND, RESEARCH_ARTIFACT_KIND, CLARIFY_ARTIFACT_KIND,
    ANSWER_ARTIFACT_KIND, TOOL_QUESTION_KIND, DRAFT_ARTIFACT_KIND, UNAVAILABLE_ARTIFACT_KIND,
}


def _button(b: dict[str, Any]) -> ReplyButton:
    button = ReplyButton(id=b["id"], title=b["title"])
    if b.get("url"):
        button["url"] = b["url"]
    return button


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
    if messages and isinstance(messages[-1], AIMessage) and _text_of(messages[-1].content) == _LANGGRAPH_OUT_OF_STEPS:
        agent_telemetry.out_of_steps.add(1)
        logger.warning("agent turn ran out of tool rounds",
                       extra={"max_tool_rounds": get_agent_settings().agent.max_tool_rounds})
        return AgentReply([OutboundMessage(OUT_OF_STEPS_MESSAGE)], billable=False)
    start = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1) + 1
    outbound: list[OutboundMessage] = []
    found_verbatim_artifact = False
    sent_texts: set[str] = set()
    asked = False
    for message in messages[start:]:
        artifact = getattr(message, "artifact", None) if isinstance(message, ToolMessage) else None
        if isinstance(artifact, dict) and artifact.get("kind") in _VERBATIM_ARTIFACT_KINDS:
            found_verbatim_artifact = True
            # Never the same message twice, and one set of clarifying questions
            # per turn (live, a second get_answer call sent them again).
            text = str(artifact.get("text") or "")
            is_questions = artifact.get("kind") in (CLARIFY_ARTIFACT_KIND, TOOL_QUESTION_KIND)
            if text in sent_texts or (is_questions and asked):
                continue
            sent_texts.add(text)
            asked = asked or is_questions
            if artifact.get("text"):
                outbound.append(OutboundMessage(
                    text=artifact["text"],
                    # A url button (the website's Connect Google) opens that page instead of answering.
                    buttons=[_button(b) for b in artifact.get("buttons", [])],
                ))
            # A second message after it, with its own buttons (the plan offer:
            # a long answer can't carry buttons itself).
            follow_up = artifact.get("follow_up")
            if isinstance(follow_up, dict) and follow_up.get("text"):
                outbound.append(OutboundMessage(
                    text=str(follow_up["text"]),
                    buttons=[{"id": b["id"], "title": b["title"]} for b in follow_up.get("buttons", [])],
                ))
    if found_verbatim_artifact:
        return AgentReply(outbound)
    return AgentReply.from_text(without_emoji(_text_of(messages[-1].content)))   # the model's own words


async def _repair(graph: Any, user_id: uuid.UUID) -> None:
    """repair_interrupted_turn, never raising: a failed check leaves the
    turn as it would have been without it."""
    try:
        await repair_interrupted_turn(graph, thread_id_for(user_id), turn_timeout_seconds=get_agent_settings().agent.turn_timeout_seconds)
    except Exception:
        logger.warning("could not check the thread for an interrupted turn", exc_info=True)


# The waiting items the reply router sees (newest first): every live one and
# every one that timed out unanswered - no time window. Retention
# (chat_retention_days) bounds them; this bounds an odd case.
MAX_WAITING_IN_PROMPT = 30


async def _route(graph: Any, user_id: uuid.UUID, question: str) -> tuple[router.Decision, list[Item]]:
    """What the message is (agent/reply/router.py), with what is waiting.
    New - the agent handles it as usual - on any failure."""
    # A legacy button's words ("Just suggest - ...") answer the message they
    # were on, never an older waiting item (live 2026-12-04: "Just suggest"
    # on interview questions was taken as an email's content).
    if question.strip() in answer_buttons.TAP_MESSAGES.values():
        return router.NEW, []
    try:
        items = pending.as_items(await pending.candidates(user_id))
        if len(items) > MAX_WAITING_IN_PROMPT:
            # Retention keeps this to a few dozen; more means something keeps opening items.
            logger.warning("more waiting items than the router sees", extra={"waiting": len(items)})
            items = items[:MAX_WAITING_IN_PROMPT]
        if not items:
            # Nothing is waiting, so it can't be a reply: the agent takes it as a message, with
            # the conversation ("retry the above prompt" - owner, 2026-12-30). No router call.
            return router.NEW, []
        thread = await memory_context.load_thread(graph, thread_id_for(user_id))   # this chat's words (web or WhatsApp)
        recent = memory_context.recent_exchanges(thread, memory_context.CONFIRM_TURNS)
    except Exception:
        logger.warning("could not read what is waiting", exc_info=True)
        return router.NEW, []
    decision = await router.decide(question, recent, items, user_id=user_id)
    logger.info("reply routed", extra={"decision": decision.decision, "answer": decision.answer, "waiting": len(items),
                                       "sure": decision.sure, "timed_out": sum(i.timed_out for i in items),
                                       "answers": 1 + len(decision.more) if decision.decision == "answer" else 0,
                                       "rest": bool(decision.rest)})
    return decision, items


@token_scope()
async def ainvoke_agent(  # noqa: PLR0913 - the message and what came with it
    user_id: uuid.UUID, from_number: str, question: str, inbound_message_id: str | None = None,
    follows: str | None = None, reply_to: str | None = None,
) -> AgentReply:
    # Only an allowlisted number gets the reminder tool and prompt; everyone
    # else is served by the unchanged agent (see FeatureFlags in
    # wi_common.config).
    include_reminders = reminders_on_for(from_number)
    graph = await graph_for(user_id, include_reminders)
    # A run the last process didn't finish (a restart mid-tool) left a tool
    # call without a result; the model would refuse the whole thread.
    await _repair(graph, user_id)
    config = _run_config(user_id, from_number, inbound_message_id)

    # Every message first: a tapped button goes straight to its item; a
    # typed one is read by the reply router (agent/reply/). Answers to what
    # is waiting, thanks and rubbish are handled in code (agent/reply/
    # handle.py); only a new request - or a change to a draft - reaches the
    # agent.
    open_items_on = get_agent_settings().agent.open_items_enabled
    tap = open_items.parse_tap(question) if open_items_on else None
    # A swipe-reply quoting a waiting item's message goes to that item.
    plan = await _swiped(user_id, reply_to, question, config) if open_items_on and tap is None and reply_to else None
    if tap is not None:
        plan = await reply_handle.for_tap(user_id, *tap, config)
    elif plan is None:
        decision, items = await _route(graph, user_id, question)
        plan = await reply_handle.for_decision(decision, items, user_id, config, question)
    # `follows`: this came in while the previous reply was being written (whatsapp/inbox.py).
    extra = follow_up_note(follows) if follows else ""
    reply = await _carry_out(graph, config, [plan, *plan.more], plan.words or question, plan.rest, extra)
    # What Wi saved on its own since their last message: said once, with [Undo], after
    # whichever reply this is - the agent's or one written in code (memory/extraction.py).
    if reply.messages and memory_extraction.enabled() and (note := await memory_extraction.announcement(user_id)):
        reply.messages.append(note)
    return reply


async def _swiped(user_id: uuid.UUID, reply_to: str, question: str, config: RunnableConfig) -> reply_handle.Plan | None:
    """reply_handle.for_swipe; None (read as usual) on any failure."""
    try:
        return await reply_handle.for_swipe(user_id, reply_to, question, config)
    except Exception:
        logger.warning("could not read the swipe-reply - reading the message as usual", exc_info=True)
        return None


def follow_up_note(previous: str) -> str:
    """In front of a message that came in while the agent was still
    answering `previous` (whatsapp/inbox.py, W-008)."""
    return (f"[This message came in while you were still answering their previous one (\"{previous[:300]}\"), "
            "and your reply to that has just gone out. Treat it as part of that request: act on what it adds or "
            "changes. Don't repeat your last reply; if nothing changes, say so in one line.]")


async def _carry_out(  # noqa: PLR0913 - the turn's parts
    graph: Any, config: RunnableConfig, plans: list[reply_handle.Plan], said: str, rest: str,
    extra_note: str = "",
) -> AgentReply:
    """Every answer in the message, in order ("yes send it, and tomorrow for
    the reminder" is two). A part only the agent can finish (a tool's
    details it has to look up) runs the agent once, first, on the whole
    message - which then also covers any new request in it. The user's
    message goes into the thread once."""
    notes = " ".join([*(p.note for p in plans if p.agent_runs and p.note), *([extra_note] if extra_note else [])])
    if all(p.agent_runs for p in plans):
        reply = await _run_agent(graph, config, f"{notes} {said}" if notes else said)
        if plans[0].replaces:
            # "Make it 4pm": the agent drafted the new version; the old one's [Yes] must not send.
            await pending.supersede(config["configurable"]["user_id"], plans[0].replaces)
        return reply
    messages: list[OutboundMessage] = []
    recorded = False
    if any(p.agent_runs for p in plans):
        messages += (await _run_agent(graph, config, f"{notes} {said}".strip())).messages
        recorded, rest = True, ""
    for plan in plans:
        if plan.agent_runs:
            continue
        words = "" if recorded else said
        if plan.reply is not None:
            await _record(graph, config, words, plan.reply.text)
            messages += plan.reply.messages
        else:
            messages += (await _answer_in_code(graph, config, words, plan)).messages
        recorded = True
    if rest:
        messages += (await _run_agent(graph, config, rest)).messages
    return AgentReply(messages)


async def _turn_inputs(config: RunnableConfig, question: str) -> dict[str, Any]:
    """Who the user is, for this turn: the graph's input without the
    messages (and get_answer's state when it runs in code)."""
    user_id, from_number = config["configurable"]["user_id"], config["configurable"]["from_number"]
    # The user's own time zone (what they set > Google Calendar > phone
    # country), so "4pm" and "tomorrow" mean their local time.
    tz_name, _ = await resolve_timezone(user_id, from_number)
    # identity: who they are (users table) - for the prompt, clarification and research.
    identity = await user_identity.load(user_id, tz_name)
    # preferences: how to treat them, all of them; memory: what Wi remembers
    # that matches this message. Never sent to the web-search model.
    preferences = await user_preferences.load(user_id)
    recall = await user_memory.recall(user_id, memory_context.user_text(question))
    # The same, as plain lines, for the helpers (clarification, criticality).
    # background: their work, education and approved "about me", for every question
    # (not only career ones) - kept out of `profile`, which reaches the web-search model.
    background = await user_identity.background(user_id)
    known = memory_context.about_user_text("\n".join(t for t in (identity.text(), background) if t), preferences, recall.texts)
    # memory: background and preferences, the same on every message (system message);
    # recalled: what matched this message (the turn context).
    return {"user_id": user_id, "from_number": from_number, "timezone": tz_name, "profile": identity.text(),
            "about_user": known, "memory": user_identity.background_section(background)
            + user_preferences.prompt_section(preferences), "recalled": user_memory.prompt_section(recall).strip(),
            "waiting": await _waiting_text(user_id)}


async def _waiting_text(user_id: uuid.UUID) -> str:
    """What still waits on the user, one line each (titles only, no email text), for
    the turn context. Never raises: a failed read only means less context."""
    if not get_agent_settings().agent.open_items_enabled:
        return ""
    try:
        items = await open_items.waiting_list(user_id)
    except Exception:
        logger.warning("could not read the waiting list", exc_info=True)
        return ""
    return "\n".join(f"- {item.title}" for item in items[:8])


async def _run_agent(graph: Any, config: RunnableConfig, content: str) -> AgentReply:
    # thread_id=str(user_id), not from_number - this is what makes the
    # account's history persist as one thread across separate webhook
    # calls AND across channels (memory/chat/checkpoints.py).
    inputs = await _turn_inputs(config, content)
    # Stamped with the time it arrived, so chat retention knows its age (messages.py).
    message = thread_messages.user_message(content)
    result = await graph.ainvoke({"messages": [message], **inputs}, config=config)
    # What they said may be worth keeping: read once the chat goes quiet (memory/extraction.py).
    if memory_context.user_text(content):
        await memory_extraction.note_turn(config["configurable"]["user_id"], thread_messages.stamped_time(message))
    log_tools_used(result.get("messages") or [])
    # No "... still waiting - want to finish it?" after the answer (owner,
    # 2026-12-15: don't show it). What waits stays on the waiting list.
    return reply_from_result(result)


def tools_used(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    """This turn's tool calls (everything after the last user message): the
    tool, what kind of result it gave (its artifact's kind: a connect
    prompt, a draft, questions...), how long the result was, and whether it
    failed. Never the content - it can hold emails and events."""
    last_user = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    used = []
    for message in messages[last_user + 1:]:
        if isinstance(message, ToolMessage):
            artifact = message.artifact if isinstance(message.artifact, dict) else {}
            used.append({"tool": message.name or "?", "result": str(artifact.get("kind") or "text"),
                         "chars": len(str(message.content)), "error": message.status == "error"})
    return used


def log_tools_used(messages: Sequence[BaseMessage]) -> None:
    """One log line per turn with the tools it used (W-017): without it a
    turn's log shows the routing but not which tool ran or what it found."""
    used = tools_used(messages)
    logger.info("tools used", extra={"tools": used, "tool_count": len(used),
                                     "tool_errors": sum(1 for u in used if u["error"])})


async def _answer_in_code(graph: Any, config: RunnableConfig, said: str, plan: reply_handle.Plan) -> AgentReply:
    """Answers to clarifying questions, or the plan offer's yes: get_answer
    on the complete request, without the agent. Written to the chat as the
    agent would have (a get_answer call and its result), so the next turn -
    and the cards after it (whatsapp/turns.py) - see it."""
    question = plan.answer or said
    thread = await memory_context.load_thread(graph, str(config["configurable"]["thread_id"]))   # this chat's thread
    said_now = [thread_messages.user_message(said)] if said else []
    state = {**await _turn_inputs(config, question), "messages": [*thread, *said_now]}
    text, artifact = await answers.answer(question, plan.details, config, state, make_plan=plan.make_plan,
                                                  answered=True)
    call = {"id": f"code_{uuid.uuid4().hex[:16]}", "name": "get_answer", "args": {"question": question}}
    called = [AIMessage("", tool_calls=[call]), ToolMessage(text, tool_call_id=call["id"], name="get_answer", artifact=artifact)]
    reply = reply_from_result({"messages": [HumanMessage(said), *called]})
    await _record(graph, config, said, reply.text, called)
    return reply


async def _record(graph: Any, config: RunnableConfig, said: str, text: str, called: Sequence[BaseMessage] = ()) -> None:
    """Writes a turn handled in code to the account's thread, as if the agent
    had run: the user's message, any call made for it, and Wi's reply. The
    next message has it as context (without it a stale question stays the
    last thing Wi said). Best effort: never fails the reply."""
    # said "": the user's message is already in the thread (a second answer in it).
    messages: list[BaseMessage] = [*([thread_messages.user_message(said)] if said else []), *called]
    if text:
        messages.append(thread_messages.assistant_message(text))
    try:
        await asyncio.wait_for(graph.aupdate_state(config, {"messages": messages}, as_node="agent"),
                               _HISTORY_WRITE_TIMEOUT_SECONDS)
    except Exception:
        logger.warning("could not record a reply made in code in the agent thread", exc_info=True)


def _run_config(user_id: uuid.UUID, from_number: str, inbound_message_id: str | None) -> RunnableConfig:
    return {
        "configurable": {
            "user_id": user_id, "from_number": from_number, "thread_id": thread_id_for(user_id),
            # Meta's id for this inbound message - tools that must not act
            # twice on a redelivered webhook (manage_reminders) key off it.
            "inbound_message_id": inbound_message_id,
        },
        # Every model call in this run is attributed to this user
        # (llm_gateway.budget.BudgetCallback reads it).
        "metadata": usage_metadata(LLMUsage(Feature.AGENT_REPLY, user_id)),
        "callbacks": [ToolMetricsCallback()],
        # How many rounds of tools one turn may take (AGENT_MAX_TOOL_ROUNDS).
        "recursion_limit": recursion_limit(get_agent_settings().agent.max_tool_rounds),
    }


# Never run twice on a resume: a restart may have cut it off after the real
# write (the email sent, the order placed) but before the result was saved.
# It gets the interrupted result instead, which tells the model to check.
# confirm_pending is no longer a tool (yes is carried out in code, agent/reply/),
# but threads from before may still end on a call to it.
_NOT_REPEATED_ON_RESUME = frozenset({"confirm_pending"})


async def resume_interrupted_run(user_id: uuid.UUID, from_number: str, inbound_message_id: str | None) -> AgentReply | None:
    """Continues the account's run from its last checkpoint when a restart
    stopped it partway (whatsapp/recovery.py). None when there is nothing to
    continue: the turn never reached the agent, or the run had finished.

    Pending tools run again from the saved state - reads, drafts and
    manage_reminders (which keys its writes off inbound_message_id) are
    safe to repeat - except _NOT_REPEATED_ON_RESUME."""
    include_reminders = reminders_on_for(from_number)
    graph = await graph_for(user_id, include_reminders)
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


async def append_to_thread(user_id: uuid.UUID, from_number: str, messages: list[BaseMessage]) -> None:
    """Adds messages to the end of the account's thread (accounts.merge: the
    words of an account folded into this one). Raises on failure."""
    graph = get_agent_graph(reminders_on_for(from_number))
    await _repair(graph, user_id)
    await graph.aupdate_state({"configurable": {"thread_id": thread_id_for(user_id)}}, {"messages": messages})


async def record_assistant_message(user_id: uuid.UUID, from_number: str, text: str) -> None:
    """Adds a message the agent did not write - the reply to a button tap,
    which is handled outside the graph - to the account's thread.

    Without it the thread still ends on the reminder question the tap just
    answered ("Can I message you here? Yes / No"), and the model reads the
    user's NEXT message as the answer to it: measured against gpt-4o, "what
    reminders do I have" went out as confirm 3 times in 6. Recording the tap's
    outcome removes the stale question (0 of 48 misrouted).

    Best effort: a failure here must never affect the tap that was handled."""
    include_reminders = reminders_on_for(from_number)
    try:
        graph = get_agent_graph(include_reminders)
        await _repair(graph, user_id)
        await asyncio.wait_for(
            graph.aupdate_state(
                {"configurable": {"thread_id": thread_id_for(user_id)}}, {"messages": [thread_messages.assistant_message(text)]},
            ),
            _HISTORY_WRITE_TIMEOUT_SECONDS,
        )
    except Exception:
        logger.warning("could not record a tap reply in the agent thread", exc_info=True)
