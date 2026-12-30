"""search_past_chats: what the user and Wi said in earlier conversations,
past the turns the agent is sent (agent/memory/chat/search.py). Keyword
search, no extra model call; never Gmail or Calendar content."""
import uuid

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_super_root.agent import untrusted
from wi_super_root.agent.memory.chat import search as chat_search

NOTHING = "Nothing in your earlier conversations matches that."


def found_text(found: list[chat_search.Found]) -> str:
    lines = [f"[{f.said_at:%a %d %b %Y}] {'User' if f.role == 'user' else 'Wi'}: {f.text[:500]}" for f in found]
    return untrusted.wrap("earlier conversations", "\n".join(lines))


@tool
async def search_past_chats(query: str, config: RunnableConfig) -> str:
    """Search the user's earlier conversations with Wi for something said
    before that you can't see in this conversation or what you remember
    about them ("what was that hotel you suggested in October?", "like I
    told you last time"). Returns the matching messages with their dates,
    oldest first. Not for their email or calendar (those tools), and not
    for what you remember about them (it is already in your context).

    query: the key words to look for ("hotel Goa", "daughter school").
    """
    raw = config["configurable"]["user_id"]
    user_id = raw if isinstance(raw, uuid.UUID) else uuid.UUID(str(raw))
    found = await chat_search.find(user_id, query)
    return found_text(found) if found else NOTHING
