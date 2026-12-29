"""Who and what every LLM call is for: the user it serves and the feature
that made it.

Every way into an LLM takes an LLMUsage explicitly and requires it:
build_client(..., usage=...), get_embeddings(..., usage=...) and
BudgetCallback(usage) for LangChain models. A call site that leaves it out
fails type checking. budget.record_usage() then writes the call's tokens
and cost to llm_usage (per day, user, feature and model) and to the
wi.llm.* metrics (per feature and model; never per user, which would give
one time series per user).

The user id stays inside Wi: it is recorded in our own database and
telemetry, never sent to the LLM provider.

Feature is a closed set, so the metrics' label values stay bounded. Add a
member when adding a new kind of LLM call.

usage_scope() covers the one case where the call is made by a library on
our behalf (Graphiti, during add_episode and search): the caller that
knows the user opens a scope around the library call, and our adapters
read it with current_usage().
"""
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum


class Feature(StrEnum):
    AGENT_REPLY = "agent.reply"
    AGENT_CONFIRMATION = "agent.confirmation"
    AGENT_TOPIC = "agent.topic"            # web chat: does a message start a new conversation?
    # A tool's missing details, filled from the user's answer (agent/clarify/).
    AGENT_CLARIFY = "agent.clarify"
    AGENT_GENERAL_KNOWLEDGE = "agent.general_knowledge"
    AGENT_MEMORY = "agent.memory"
    # Exa web search and the answer written from its results.
    AGENT_RESEARCH = "agent.research"
    EXPERT_MATCH = "expert.match"
    # "Tell Wi" on the expert's availability screen (wi_expert/expert_calendar/interpret.py).
    EXPERT_AVAILABILITY = "expert.availability"
    # The short header of a booked call's calendar events (wi_expert/expert_calendar/details.py).
    EXPERT_BOOKING = "expert.booking"
    # The starter questions and "Ask me" line of an expert's public page (wi_expert/expert_chats/starters.py).
    EXPERT_PUBLIC_PAGE = "expert.public_page"
    # The expert's digital twin answering the user in the Wi Expert chat.
    EXPERT_TWIN = "expert.twin"
    # The expert's AI twin replying in the Wi Experts chats (wi_expert/expert_chats/twin.py).
    EXPERT_CHAT_TWIN = "expert.chat_twin"
    # Building and using the training's card, embeddings and answers (wi_expert/twin_training/).
    EXPERT_TWIN_TRAINING = "expert.twin_training"
    # Reading a twin source: its embeddings and "What Wi learned" (D27). It has
    # its own per-expert cap so a big source never blocks training.
    EXPERT_TWIN_SOURCES = "expert.twin_sources"
    # The Wi Experts onboarding's AI steps (ideas, profile, expertises).
    EXPERT_ONBOARDING = "expert.onboarding"
    CIRCLE_SEARCH = "circle.search"
    RAG_ANSWER = "rag.answer"
    RAG_TOPICS = "rag.topics"
    RAG_RERANK = "rag.rerank"
    GRAPH_INGEST = "graph.ingest"
    GRAPH_SEARCH = "graph.search"
    GMAIL_FILTER = "gmail.filter"
    GMAIL_CLEAN = "gmail.clean"
    LINKEDIN_SEARCH = "linkedin.search"
    LINKEDIN_EXTRACT = "linkedin.extract"
    NUDGES_DEADLINES = "nudges.deadlines"
    NUDGES_COMMITMENTS = "nudges.commitments"
    NUDGES_TIME_PARSING = "nudges.time_parsing"
    # Which reminder setting a request means, when the agent didn't say (wi_nudges/reading.py).
    NUDGES_SETTINGS = "nudges.settings"
    PERSONFINDER_RANK = "personfinder.rank"
    GATEWAY_API = "gateway.api"
    INTERNAL_SCRIPT = "internal.script"
    # A library call that ran outside any usage_scope(): counted, and
    # visible on the dashboard as a gap to fix, rather than lost.
    UNATTRIBUTED = "unattributed"


@dataclass(frozen=True, slots=True)
class LLMUsage:
    feature: Feature
    # None only for work no user triggered (scripts, system jobs).
    user_id: uuid.UUID | None = None


_current: ContextVar[LLMUsage | None] = ContextVar("wi_llm_usage", default=None)


@contextmanager
def usage_scope(usage: LLMUsage) -> Iterator[LLMUsage]:
    """Attributes LLM calls a library makes on our behalf inside this block."""
    token = _current.set(usage)
    try:
        yield usage
    finally:
        _current.reset(token)


def current_usage(fallback_feature: Feature = Feature.UNATTRIBUTED) -> LLMUsage:
    """The innermost usage_scope's usage, or an unattributed one."""
    return _current.get() or LLMUsage(fallback_feature)
