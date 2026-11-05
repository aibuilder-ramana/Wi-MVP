"""PersonFinder v1: evidence-backed people matching over real Postgres signals.

This is an in-process package, not a separately deployed service.  The
LangGraph-facing adapter lives in wi_super_root.agent.tools; callers outside
the agent can use ``find_people`` directly for tests and future integrations.
"""

from .schemas import FindPeopleRequest, FindPeopleResponse
from .service import find_people

__all__ = ["FindPeopleRequest", "FindPeopleResponse", "find_people"]
