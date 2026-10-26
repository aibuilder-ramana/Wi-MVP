"""The onboarding graph's own, deliberately tiny tool set - 3 tools
total, none of which touch Gmail/Calendar or PendingAgentAction. This is
a hard isolation boundary, not just a prompt instruction: a mid-onboarding
user (no Google connected yet, not even necessarily named yet) is never
even capable of reaching draft_send_email/confirm_create_event/etc,
since those tools are bound into a completely separate compiled graph
(see onboarding_graph.py) that this one never shares a tool list with.
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from wi_data_access.models import User
from wi_data_access.utils.database import db_manager

from .connect_link import build_connect_link


@tool
async def set_preferred_name(name: str, config: RunnableConfig) -> str:
    """Call when the user's reply clearly gives a name or nickname they
    want to be called. Updates their profile. Does not end onboarding by
    itself - the caller advances the onboarding step regardless of
    whether this tool was called this turn.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        user.name = name
    return f"Got it, I'll call you {name}."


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


ONBOARDING_TOOLS = [set_preferred_name, start_google_connect, defer_google_connect]
