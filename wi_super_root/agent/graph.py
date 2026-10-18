"""Graph assembly and the one public entry point - ainvoke_agent(). Plain
async function, callable directly from a script with no FastAPI/webhook
dependency (see wi_answer_query/wi_rag_testing/real_user_data/test_agent.py).
"""
import uuid

from langgraph.prebuilt import create_react_agent

from .llm import build_chat_model
from .state import AgentState
from .tools import ALL_TOOLS

_SYSTEM_PROMPT = """You are Wi, a personal WhatsApp assistant with tools. Use:
- ask_personal_knowledge_base for anything about the user's own past data (email/calendar history already ingested).
- get_upcoming_events / get_recent_emails for live "what's happening right now" questions - these bypass the knowledge base and check Gmail/Calendar directly.
- draft_send_email / draft_create_event to prepare a write action - NEVER call confirm_send_email or confirm_create_event without the user first explicitly confirming in their own words.
- confirm_send_email / confirm_create_event ONLY when the user's message is an affirmative reply (yes, confirm, send it, go ahead) to something you just drafted in this conversation.
- cancel_send_email / cancel_create_event when the user declines or cancels a drafted action.
- recommend_people when the question is about finding/needing a person, service, or expertise.
- search_the_web for current/general information outside the user's own data.

You have no memory of earlier separate conversations - if a confirm/cancel tool replies that there's nothing pending of its kind but asks whether you meant the OTHER pending draft instead, call that other tool next, in this same turn - don't just relay its message back to the user as a dead end.

Be concise - this is a WhatsApp reply, not an essay. Never fabricate information not returned by a tool.
"""

_graph = None


def build_agent_graph():
    return create_react_agent(
        build_chat_model(), ALL_TOOLS, state_schema=AgentState, prompt=_SYSTEM_PROMPT,
    )


def get_agent_graph():
    global _graph
    if _graph is None:
        _graph = build_agent_graph()
    return _graph


async def ainvoke_agent(user_id: uuid.UUID, from_number: str, question: str) -> str:
    graph = get_agent_graph()
    result = await graph.ainvoke(
        {"messages": [("user", question)], "user_id": user_id, "from_number": from_number},
        config={"configurable": {"user_id": user_id, "from_number": from_number}},
    )
    return result["messages"][-1].content
