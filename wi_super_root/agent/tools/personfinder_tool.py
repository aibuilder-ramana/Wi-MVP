"""Thin LangGraph adapter for the in-process wi_personfinder package."""

import logging
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_common.config import get_settings as get_data_access_settings
from wi_personfinder import FindPeopleRequest, FindPeopleResponse
from wi_personfinder import find_people as run_personfinder

logger = logging.getLogger("wi_super_root.agent.tools.personfinder")


@tool
async def find_people(
    request: str,
    config: RunnableConfig,
    conversation_context: dict[str, Any] | None = None,
    max_results: int = 3,
) -> dict[str, Any]:
    """Find and rank real people already observed in the user's authorized
    Gmail or Calendar network who may help with a goal, decision,
    introduction, or request for experience. Use when the user asks who
    they know, who can help, or who they should speak with. This tool never
    contacts anyone and must not be used for factual lookups, email
    summaries, or drafting a message to a person already named by the user.
    """
    user_id = config["configurable"]["user_id"]
    from_number = str(config["configurable"].get("from_number") or "")
    flags = get_data_access_settings().feature_flags
    if not flags.personfinder_enabled_for(from_number):
        return FindPeopleResponse(status="temporarily_unavailable").model_dump(
            mode="json"
        )

    try:
        query = FindPeopleRequest(
            request=request,
            conversation_context=conversation_context,
            max_results=max(1, min(max_results, 3)),
        )
        result = await run_personfinder(user_id, query)
        return result.model_dump(mode="json")
    except Exception:
        logger.exception("PersonFinder failed", extra={"user_id": str(user_id)})
        return FindPeopleResponse(status="temporarily_unavailable").model_dump(
            mode="json"
        )
