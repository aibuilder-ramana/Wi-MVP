"""A second, separate, tiny compiled agent graph just for onboarding -
not a dynamic-prompt swap on the real ALL_TOOLS graph. create_react_agent
binds its tool list once, at build time, in the installed LangGraph
version (confirmed directly) - a prompt alone can tell a model "don't use
those other tools yet," but can't make them unreachable. A not-yet-named,
no-Google-connected cold-start user should never be one model mistake
away from reaching draft_send_email/confirm_create_event - a second
graph with a 3-tool surface (onboarding_tools.py) makes that impossible
by construction, not just by instruction.

Shares the real graph's checkpointer and thread_id=from_number
(graph.py), so the moment onboarding ends and pipeline.py starts calling
the real graph for this number, it already sees the onboarding exchange
in its message history - no context lost at the handoff.
"""
from langchain_core.messages import SystemMessage
from langgraph.prebuilt import create_react_agent

from . import onboarding_state
from .checkpointer import get_checkpointer
from .llm import build_chat_model
from .onboarding_tools import ONBOARDING_TOOLS
from .state import AgentState

_AWAITING_NAME_PROMPT = """You're Wi, mid-onboarding a brand-new WhatsApp user. You already greeted them and asked what to call them. Look at their reply: if it clearly contains a name or nickname they want to be called, call set_preferred_name with it. If it's clearly not a name (a question, a greeting, "skip", filler), don't call any tool - just move on warmly.

Either way, in THIS SAME reply also: (1) briefly mention 2-3 things you can help with (reading/searching their Gmail, checking their calendar, drafting emails or events), and (2) ask if they'd like to connect their Gmail/Calendar now. Keep it to 2-3 short WhatsApp-length lines total."""

_AWAITING_CONNECT_CHOICE_PROMPT = """You're Wi, finishing onboarding a brand-new WhatsApp user. You just asked if they want to connect Gmail/Calendar. If their reply is a yes, call start_google_connect and relay the link it gives you exactly as returned. If it's a no/not now/skip, call defer_google_connect and relay its message. If their reply is ambiguous or is actually an unrelated question, treat it as a "not now" (call defer_google_connect) and briefly note they can connect anytime - don't block on getting a clear yes/no."""


def _onboarding_prompt(state: AgentState) -> list:
    """A callable `prompt` must return the FULL message list (system +
    conversation), not just a prompt string - confirmed directly against
    the installed langgraph's _get_prompt_runnable, which treats a plain
    callable's return value the same way it builds [system_message] +
    messages for the str/SystemMessage cases.
    """
    step = state.get("onboarding_step")
    text = (
        _AWAITING_NAME_PROMPT
        if step == onboarding_state.AWAITING_NAME
        else _AWAITING_CONNECT_CHOICE_PROMPT
    )
    return [SystemMessage(content=text)] + state["messages"]


_onboarding_graph = None


def build_onboarding_graph():
    return create_react_agent(
        build_chat_model(), ONBOARDING_TOOLS, state_schema=AgentState,
        prompt=_onboarding_prompt, checkpointer=get_checkpointer(),
    )


def get_onboarding_graph():
    global _onboarding_graph
    if _onboarding_graph is None:
        _onboarding_graph = build_onboarding_graph()
    return _onboarding_graph
