"""Reuses the existing gpt-5-search-api model-swap (query/helpers.py's
answer_from_general_knowledge) through the same LLMClient path every other
call in this codebase already uses - zero new external dependency/API key.
A dedicated search API (e.g. Tavily) is a later drop-in swap of this one
function's body if the model-swap's grounding proves insufficient - not
needed for this first version.
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_rag.answer.helpers import answer_from_general_knowledge


@tool
async def search_the_web(query: str, config: RunnableConfig) -> str:
    """Search the live internet for current information that is NOT in the
    user's own personal data - news, general facts, anything outside their
    own email/calendar history. Do not use this for questions about the
    user's own data.
    """
    return await answer_from_general_knowledge(query, user_id=config["configurable"]["user_id"])
