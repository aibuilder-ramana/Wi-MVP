"""The quick web answer: the search-capable model (answer_from_general_
knowledge in wi_rag), for facts, news, prices and anything general that
isn't a critical request (those are researched with Exa before the agent
runs - clarify/router.py).

The agent's query alone loses what makes an answer fit this user - asked
for bachelor party destinations, the search model listed Miami and Vegas
for a user in India, dated December 2023. So the tool also sends:

- today's date in the user's own time zone (not UTC);
- their time zone, from which the model answers for their country, in
  their currency and units;
- their last few messages in this conversation (their words only - never
  Wi's replies or tool results, which hold email and calendar content), so
  details like "6 of us, 20k each" reach the search even when the agent's
  query drops them.
"""
from typing import Annotated, Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from wi_rag.answer.helpers import answer_from_general_knowledge
from wi_super_root.criticality import context as criticality_context
from wi_super_root.research.answer import _today

_RECENT_MESSAGES = 4


def about_user(state: dict[str, Any]) -> str:
    tz_name = state.get("timezone")
    texts = [
        criticality_context.user_text(m.content)
        for m in state.get("messages") or [] if isinstance(m, HumanMessage) and isinstance(m.content, str)
    ]
    recent = [t for t in texts if t][-_RECENT_MESSAGES:]
    parts = []
    if tz_name:
        parts.append(f"time zone {tz_name}")
    if recent:
        parts.append("their recent messages, oldest first: " + " | ".join(recent))
    return "; ".join(parts)


@tool
async def search_the_web(query: str, config: RunnableConfig, state: Annotated[dict[str, Any], InjectedState]) -> str:
    """Search the live internet for current information that is NOT in the
    user's own personal data - news, general facts, anything outside their
    own email/calendar history. Do not use this for questions about the
    user's own data.
    """
    answer = await answer_from_general_knowledge(
        query, user_id=config["configurable"]["user_id"],
        today=_today(state.get("timezone")), about_user=about_user(state),
    )
    return str(answer)
