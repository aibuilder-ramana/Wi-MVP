"""The post-signup connect step: a second, separate, tiny compiled agent
graph - not a dynamic-prompt swap on the real ALL_TOOLS graph.
create_react_agent binds its tool list once, at build time, in the
installed LangGraph version (confirmed directly) - a prompt alone can
tell a model "don't use those other tools yet," but can't make them
unreachable. A no-Google-connected, mid-onboarding user should never be
one model mistake away from reaching draft_send_email/confirm_create_event
- a second graph with a 2-tool surface makes that impossible by
construction, not just by instruction.

Shares the real graph's checkpointer and thread_id=str(user_id)
(graph.py; set by onboarding.continue_onboarding, not here), so the
moment onboarding ends and pipeline.py starts calling the real graph for
this account, it already sees this onboarding exchange in its message
history - no context lost at that handoff. (presignup_graph.py's own
turns are on a different thread, keyed by from_number since no
user_id exists yet at that point - see onboarding.py's docstring.)

The one onboarding_step value a User row holds while here
(AWAITING_CONNECT_CHOICE) is set by presignup_graph.confirm_signup and
read by pipeline.py - inlined as a plain string, not a shared constants
module, since nothing else needs to know this vocabulary.
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

from .checkpointer import get_checkpointer
from .llm import build_chat_model
from .state import AgentState
from .tools._google_connection import build_connect_link

AWAITING_CONNECT_CHOICE = "AWAITING_CONNECT_CHOICE"

_SYSTEM_PROMPT = """You're Wi, finishing onboarding a brand-new WhatsApp user. You just asked if they want to connect Gmail/Calendar. If their reply is a yes, call start_google_connect and relay the link it gives you exactly as returned. If it's a no/not now/skip, call defer_google_connect and relay its message. If their reply is ambiguous or is actually an unrelated question, treat it as a "not now" (call defer_google_connect) and briefly note they can connect anytime - don't block on getting a clear yes/no."""


@tool
async def start_google_connect(config: RunnableConfig) -> str:
    """Call when the user says yes to connecting Gmail/Calendar. Mints a
    one-click connect link and returns it - relay the link text exactly
    as returned, don't paraphrase or shorten the URL itself.
    """
    user_id = config["configurable"]["user_id"]
    link = await build_connect_link(user_id)
    return f"Great - connect here: {link}\n(This link is just for you and expires soon.)"


@tool
async def defer_google_connect(config: RunnableConfig) -> str:
    """Call when the user says no / not now / skip to connecting Google."""
    return "No problem - you can connect anytime, and I'll ask again if you ask something I need Google for."


ONBOARDING_TOOLS = [start_google_connect, defer_google_connect]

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
