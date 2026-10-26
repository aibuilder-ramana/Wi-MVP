"""Graph state for presignup_graph.py - deliberately NOT AgentState: no
user_id exists yet at this point (that's the whole premise - nobody is
signed up until confirm_signup actually creates the row), so reusing a
schema with a required user_id field would be wrong here, not just
unused.
"""
from typing import Annotated, Optional

from langgraph.graph.message import add_messages
from langgraph.managed import RemainingSteps
from typing_extensions import NotRequired, TypedDict


class PresignupState(TypedDict):
    messages: Annotated[list, add_messages]
    remaining_steps: NotRequired[RemainingSteps]
    from_number: str
    profile_name: Optional[str]
