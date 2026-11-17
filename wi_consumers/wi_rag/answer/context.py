"""Shared state every query pipeline step reads/writes.

Nothing here is private to one step - that's the point, it's how a later
step can use what an earlier one found without the two being wired
directly to each other. A step marks the pipeline finished by setting
`answer`; answer_query (see __init__.py) stops as soon as that happens.
"""
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Tuple

from graphiti_core.search.search_config import SearchResults


@dataclass
class QueryContext:
    user_id: uuid.UUID
    question: str
    # True when the caller has already decided this question needs the
    # personal knowledge base - the LangGraph agent's own tool-calling
    # (real OpenAI/Anthropic function-calling, not this package's 4-bucket
    # prompt) already made that decision before ever invoking this
    # pipeline, via ask_personal_knowledge_base's own tool description.
    # Re-classifying here would be redundant at best, and at worst could
    # override what the agent already correctly decided (e.g. a genuine
    # personal question misfiring as UNCLEAR here, even though the agent
    # specifically chose this tool for it). wi_demo (no agent, no tool
    # selection of its own) always leaves this False and keeps the full
    # classification gate - it has nothing else to decide intent with.
    skip_intent_classification: bool = False
    intent: str = ""
    keywords: list[str] = field(default_factory=list)
    since: datetime | None = None
    until: datetime | None = None
    # Set only for a genuine two-period comparison ("this month vs last
    # month") - (label, start, end) per period, in the order named in the
    # question. since/until above still hold the UNION of both periods (so
    # existing retrieval needs no separate code path), while this tells
    # SynthesizeAnswer the real boundaries so it can bucket each fact by its
    # own (date:) annotation instead of guessing which period it belongs to.
    comparison_periods: list[tuple[str, datetime, datetime]] | None = None
    entity_types: list[str] = field(default_factory=list)
    results: SearchResults | None = None
    facts: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    communities: list[str] = field(default_factory=list)
    # Set by CheckDataCompleteness when `since` precedes how far backfill
    # has actually gotten AND a sync is genuinely still running - tells
    # SynthesizeAnswer the data it's working from is a partial window, not
    # the full requested range, so it can say so instead of presenting a
    # partial answer as complete.
    completeness_caveat: str | None = None
    answer: str | None = None
