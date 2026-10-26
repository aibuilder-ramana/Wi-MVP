"""A second, separate, tiny compiled agent graph for the post-signup
connect step - not a dynamic-prompt swap on the real ALL_TOOLS graph.
create_react_agent binds its tool list once, at build time, in the
installed LangGraph version (confirmed directly) - a prompt alone can
tell a model "don't use those other tools yet," but can't make them
unreachable. A no-Google-connected, mid-onboarding user should never be
one model mistake away from reaching draft_send_email/confirm_create_event
- a second graph with a 2-tool surface (onboarding_tools.py) makes that
impossible by construction, not just by instruction.

Shares the real graph's checkpointer and thread_id=from_number
(graph.py), so the moment onboarding ends and pipeline.py starts calling
the real graph for this number, it already sees the whole onboarding
exchange (including presignup_graph.py's own turns, same thread) in its
message history - no context lost at any handoff.
"""
from langgraph.prebuilt import create_react_agent

from .checkpointer import get_checkpointer
from .llm import build_chat_model
from .onboarding_tools import ONBOARDING_TOOLS
from .state import AgentState

_SYSTEM_PROMPT = """You're Wi, finishing onboarding a brand-new WhatsApp user. You just asked if they want to connect Gmail/Calendar. If their reply is a yes, call start_google_connect and relay the link it gives you exactly as returned. If it's a no/not now/skip, call defer_google_connect and relay its message. If their reply is ambiguous or is actually an unrelated question, treat it as a "not now" (call defer_google_connect) and briefly note they can connect anytime - don't block on getting a clear yes/no."""

_onboarding_graph = None


def build_onboarding_graph():
    return create_react_agent(
        build_chat_model(), ONBOARDING_TOOLS, state_schema=AgentState,
        prompt=_SYSTEM_PROMPT, checkpointer=get_checkpointer(),
    )


def get_onboarding_graph():
    global _onboarding_graph
    if _onboarding_graph is None:
        _onboarding_graph = build_onboarding_graph()
    return _onboarding_graph
