"""Graph assembly and the one public entry point - ainvoke_agent(). Plain
async function, callable directly from a script with no FastAPI/webhook
dependency (see wi_answer_query/wi_rag_testing/real_user_data/test_agent.py).

Conversation memory: the graph is compiled with the Postgres checkpointer
(checkpointer.py), keyed by thread_id=str(user_id) - NOT the channel
address (from_number) - so the same account's history is one continuous
thread no matter which channel a message arrives on (WhatsApp today;
iMessage/ChatGPT/the Wi app later all resolve to the same user_id before
calling here). See checkpointer.py's docstring for why this was added.
get_agent_graph() can only be called after init_checkpointer() has run
(app startup).

Confirm/cancel detection: whether a message means "go ahead" or "drop
it" relative to a pending draft is NOT decided by keyword-matching this
prompt - confirmed live that a hardcoded example-word list here ("yes",
"confirm", "go ahead"...) missed real phrasing ("book it") and still let
the model re-draft instead of confirming on unambiguous language. Fixed
by moving that judgment into its own dedicated, structured classifier
call (helpers/_confirmation_classifier.py) that runs once per turn,
BEFORE this prompt is even used, whenever exactly one draft is pending -
see ainvoke_agent below. Its verdict gets folded into the human message
itself as a bracketed note; this prompt just has to trust and act on
that note when present, not re-derive the judgment itself from examples.
"""
import uuid

from langgraph.prebuilt import create_react_agent

from .checkpointer import get_checkpointer
from .llm import build_chat_model
from .state import AgentState
from .tools import ALL_TOOLS
from .helpers._confirmation_classifier import classify_pending_reply
from .helpers._pending_actions import describe_single_pending_action

_SYSTEM_PROMPT = """You are Wi, a personal WhatsApp assistant with tools. Use:
- connect_account when the user explicitly asks to connect/link/set up/reconnect an account or integration ("connect my google", "link gmail", "connect outlook") - as opposed to a question that merely needs a connection, which the relevant tool below already handles on its own by replying with a connect link inline.
- search_emails for anything about the user's Gmail with a filter - a sender, a topic, a date range ("is there an email from ramana", "anything about the invoice", "emails from amazon last week"). This searches live, directly against Gmail, always current.
- get_upcoming_events / get_recent_emails for live "what's happening right now" questions with NO filter at all - these just list what's there.
- find_people when the user asks who they know, who can help, who has relevant experience, or who they should speak with for a goal, problem, decision, or introduction. Pass the user's actual ask and only relevant constraints established in the current conversation. Do NOT use it for a purely factual question, an email/calendar lookup, a request to summarize messages, a task that merely names an intended recipient, or a broad advice question that does not ask for a person. It searches observed Gmail/Calendar relationships only and never contacts anyone.
- draft_send_email / draft_create_event to prepare a write action, or to CHANGE a detail of a draft you haven't sent/created yet (e.g. "change the time to 3pm" - just call the draft tool again with the corrected fields, don't ask the user to restate the whole thing).
- confirm_send_email / confirm_create_event to actually go ahead with a drafted action, cancel_send_email / cancel_create_event to drop it. A message may arrive with a bracketed note like "[Pending-action classifier: CONFIRM]" or "[...: CANCEL]" prepended to it - that's a dedicated classifier's verdict on what the message means relative to the pending draft, computed before you ever see it. Trust it and call the matching tool immediately; don't re-ask the user or re-draft just because the wording underneath the note doesn't match some example you'd expect. When there's no such note, use your own judgment the same way you would for anything else.
- search_the_web for current/general information outside the user's own data.

You see this WhatsApp number's earlier messages in this same conversation - use them to resolve "it"/"that"/"the one from before" against what was actually said or drafted earlier, rather than asking the user to repeat themselves. If a confirm/cancel tool replies that there's nothing pending of its kind but asks whether you meant the OTHER pending draft instead, call that other tool next, in this same turn - don't just relay its message back to the user as a dead end.

Be concise - this is a WhatsApp reply, not an essay. Never fabricate information not returned by a tool.
"""

_graph = None


def build_agent_graph():
    return create_react_agent(
        build_chat_model(), ALL_TOOLS, state_schema=AgentState, prompt=_SYSTEM_PROMPT,
        checkpointer=get_checkpointer(),
    )


def get_agent_graph():
    global _graph
    if _graph is None:
        _graph = build_agent_graph()
    return _graph


async def ainvoke_agent(user_id: uuid.UUID, from_number: str, question: str) -> str:
    graph = get_agent_graph()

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
    if pending_description is not None:
        label = await classify_pending_reply(question, pending_description)
        if label in ("CONFIRM", "CANCEL"):
            content = f"[Pending-action classifier: {label}] {question}"

    # thread_id=str(user_id), not from_number - this is what makes the
    # account's history persist as one thread across separate webhook
    # calls AND across channels (checkpointer.py). from_number is still
    # passed through in state/config for logging/tools, but no tool
    # reads it today (confirmed) - it's not used for history lookup.
    result = await graph.ainvoke(
        {"messages": [("user", content)], "user_id": user_id, "from_number": from_number},
        config={"configurable": {"user_id": user_id, "from_number": from_number, "thread_id": str(user_id)}},
    )
    return result["messages"][-1].content
