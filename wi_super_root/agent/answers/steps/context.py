"""What every answer step reads and writes (steps/__init__.py runs them in order)."""
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_core.runnables import RunnableConfig

from wi_super_root.agent.clarify import question as clarify_question
from wi_super_root.agent.memory.chat import window as memory_context

RESEARCH_ARTIFACT_KIND = "research"
ANSWER_ARTIFACT_KIND = "answer"   # a quick answer sent as it is (with a plan offer after it)
ALREADY_ASKED = ("These questions were already sent to the user. Stop here and wait for their reply - "
                 "don't call get_answer again in this turn.")

Reply = tuple[str, dict[str, Any] | None]


@dataclass
class AnswerContext:
    question: str
    details: str
    config: RunnableConfig
    state: dict[str, Any]
    make_plan: bool = False
    answered: bool = False                     # the user just answered Wi's clarifying questions (agent/reply/)
    check: clarify_question.Check | None = None      # step02: clarification
    verdict: Any = None                        # step03: criticality
    deep: bool = False                         # step03: research or the quick answer
    urgent: bool = False
    follow_up: str = ""                        # step04: a line after the answer
    text: str = ""                             # step05: the answer
    artifact: dict[str, Any] | None = None     # step05: how it is sent
    reply: Reply | None = None                 # set = done (get_answer returns it)

    @property
    def user_id(self) -> uuid.UUID:
        return self.config["configurable"]["user_id"]  # type: ignore[no-any-return]

    @property
    def from_number(self) -> str:
        return str(self.config["configurable"].get("from_number") or "")


def is_done(ctx: AnswerContext) -> bool:
    return ctx.reply is not None


def with_profile(details: str, profile_text: str | None) -> str:
    known = (profile_text or "").replace("\n", "; ").strip()
    details = details.strip()
    if not known:
        return details
    return f"{details} | about the user: {known}" if details else f"about the user: {known}"


def about_user(state: dict[str, Any], details: str = "") -> str:
    """For the quick answer: time zone, profile, the agent's details and the
    last turns of the conversation (agent/memory/chat/window.py)."""
    parts = []
    if tz_name := state.get("timezone"):
        parts.append(f"time zone {tz_name}")
    if profile := with_profile(details, state.get("profile")):
        parts.append(profile)
    # The user's words only: this model searches the web with them, and Wi's
    # replies can quote email or calendar content.
    recent = memory_context.recent_exchanges(state.get("messages") or [], memory_context.QUICK_ANSWER_TURNS, users_only=True)
    if recent:
        parts.append("their recent messages, oldest first: " + " | ".join(e.text[:300] for e in recent))
    return "; ".join(parts)
