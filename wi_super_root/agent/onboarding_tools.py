"""The onboarding graph's own, deliberately tiny tool set - 2 tools
total, neither of which touch Gmail/Calendar or PendingAgentAction. This
is a hard isolation boundary, not just a prompt instruction: a
mid-onboarding user (no Google connected yet) is never even capable of
reaching draft_send_email/confirm_create_event/etc, since those tools
are bound into a completely separate compiled graph (see
onboarding_graph.py) that this one never shares a tool list with.
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from .connect_link import build_connect_link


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
