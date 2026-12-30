"""Graph state for the LangGraph agent - see docs/agent/LANGGRAPH_AGENT_PLAN.md."""
import uuid
from typing import Annotated, Optional

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from langgraph.managed import RemainingSteps
from typing_extensions import NotRequired, TypedDict


class AgentState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    # create_react_agent's own recursion-budget tracking - required on any
    # custom state_schema passed to it (confirmed live: omitting this
    # raises "Missing required key(s) {'remaining_steps'} in
    # state_schema" at graph-build time in this installed LangGraph
    # version). Not something this code reads/writes itself.
    remaining_steps: NotRequired[RemainingSteps]
    # Injected once at graph invocation (ainvoke_agent), never produced by
    # the LLM - same trust boundary answer_query(user_id, question)
    # already enforces today, since the phone number is authenticated
    # upstream (get_user_by_phone) before the agent is ever invoked.
    user_id: uuid.UUID
    from_number: str
    # The user's IANA time zone, or None when unknown - resolved once per
    # message in ainvoke_agent (user/timezone.py), read by the prompt.
    timezone: NotRequired[str | None]
    # identity: who the user is (where they live, time zone, work), as
    # prompt text - agent/memory/user_attributes.py, resolved once per message.
    profile: NotRequired[str | None]
    # Their background and preferences (all), as prompt text - the same on every message,
    # so they go in the system message (agent/memory/user_preferences.py). Kept apart from
    # `profile`, which also reaches the web-search model.
    memory: NotRequired[str | None]
    # The memories that match this message (agent/memory/user_memories.py): the turn
    # context, next to the new message (graph.turn_context), never the system message.
    recalled: NotRequired[str | None]
    waiting: NotRequired[str | None]      # what still waits on the user (turn context)
    # identity + preferences + matched memories as plain lines
    # (memory/context.about_user_text), for helpers such as criticality.
    about_user: NotRequired[str | None]
