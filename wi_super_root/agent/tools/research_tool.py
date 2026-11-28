"""research_with_sources: Exa research (research/answer.py) as a tool the
agent chooses, guided by the criticality score in front of the user's
message (clarify/router.py).

The agent can look up the user's own data first (an email, an event, an
order) and pass what it found in details, so one answer can combine
"what your landlord's email says" with "what people in your situation did".

The reply - steps, *Watch*, *Sources* - is sent exactly as returned
(graph._VERBATIM_ARTIFACT_KINDS): the agent rewriting it dropped sources
and added Markdown.
"""
from typing import Annotated, Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from wi_super_root.research import answer as _research

RESEARCH_ARTIFACT_KIND = "research"


def with_profile(details: str, profile_text: str | None) -> str:
    known = (profile_text or "").replace("\n", "; ").strip()
    details = details.strip()
    if not known:
        return details
    return f"{details} | about the user: {known}" if details else f"about the user: {known}"


@tool(response_format="content_and_artifact")
async def research_with_sources(
    question: str, details: str, config: RunnableConfig, state: Annotated[dict[str, Any], InjectedState],
) -> tuple[str, dict[str, Any]]:
    """Research advice, a recommendation, a plan or a decision from real
    people's experiences on the web, and reply with step-by-step actions,
    helpful YouTube videos and sources. Use it when the message is marked
    [Criticality: critical] and asks what to do, which to choose, whether to
    do something or how to go about it.

    question: the user's question, complete (with what they answered if Wi
    asked them first).
    details: everything that should shape the answer - what they told you,
    the "details they gave" / "not given" note if there is one, and facts
    you looked up first from their email, calendar or orders (e.g. "landlord's
    email: 15% increase from 1 Jan, 30 days' notice"). Never include email
    addresses, phone numbers or full names.

    The reply goes to the user exactly as returned: call it last, on its
    own, and add nothing after it.
    """
    user_id = config["configurable"]["user_id"]
    text = await _research.research(question, with_profile(details, state.get("profile")), user_id)
    return text, {"kind": RESEARCH_ARTIFACT_KIND, "text": text}
