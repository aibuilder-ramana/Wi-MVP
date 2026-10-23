"""Graph assembly and the one public entry point - ainvoke_agent(). Plain
async function, callable directly from a script with no FastAPI/webhook
dependency (see wi_answer_query/wi_rag_testing/real_user_data/test_agent.py).

Conversation memory: the graph is compiled with the Postgres checkpointer
(checkpointer.py), keyed by thread_id=from_number, so each WhatsApp
number's message history persists across separate webhook calls - see
checkpointer.py's docstring for why this was added. get_agent_graph()
can only be called after init_checkpointer() has run (app startup).
"""
import uuid

from langgraph.prebuilt import create_react_agent

from .checkpointer import get_checkpointer
from .llm import build_chat_model
from .state import AgentState
from .tools import ALL_TOOLS

_SYSTEM_PROMPT = """You are Wi, a personal WhatsApp assistant with tools. Use:
- ask_personal_knowledge_base for anything about the user's own past data (email/calendar history already ingested).
- get_upcoming_events / get_recent_emails for live "what's happening right now" questions - these bypass the knowledge base and check Gmail/Calendar directly.
- draft_send_email / draft_create_event to prepare a write action, or to CHANGE a detail of a draft you haven't sent/created yet (e.g. "change the time to 3pm" - just call the draft tool again with the corrected fields, don't ask the user to restate the whole thing).
- confirm_send_email / confirm_create_event when the user's message means "do it" in ANY phrasing - not just the literal words "yes"/"confirm". "book it", "send it", "go ahead", "do it", "proceed", "sounds good", a thumbs-up, or any other clear green light all count. Call the confirm tool directly - don't ask the user to confirm again just because their wording didn't literally match an example, and don't re-draft when they're confirming rather than changing something. When genuinely unsure whether they're confirming vs. changing a detail, that's the one case worth asking.
- cancel_send_email / cancel_create_event when the user declines or cancels a drafted action.
- search_the_web for current/general information outside the user's own data.

You see this WhatsApp number's earlier messages in this same conversation - use them to resolve "it"/"that"/"the one from before" and bare confirmations like "yes"/"go ahead" against what was actually said or drafted earlier, rather than asking the user to repeat themselves. If a confirm/cancel tool replies that there's nothing pending of its kind but asks whether you meant the OTHER pending draft instead, call that other tool next, in this same turn - don't just relay its message back to the user as a dead end.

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
    # thread_id=from_number is what makes this WhatsApp number's history
    # persist across separate webhook calls (checkpointer.py) - every
    # other message here is only ever used by tools, not for history
    # lookup.
    result = await graph.ainvoke(
        {"messages": [("user", question)], "user_id": user_id, "from_number": from_number},
        config={"configurable": {"user_id": user_id, "from_number": from_number, "thread_id": from_number}},
    )
    return result["messages"][-1].content
