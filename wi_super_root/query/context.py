"""Shared state every query pipeline step reads/writes.

Nothing here is private to one step - that's the point, it's how a later
step can use what an earlier one found without the two being wired
directly to each other. A step marks the pipeline finished by setting
`answer`; answer_query (see __init__.py) stops as soon as that happens.
"""
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from graphiti_core.search.search_config import SearchResults


@dataclass
class QueryContext:
    user_id: uuid.UUID
    question: str
    intent: str = ""
    keywords: List[str] = field(default_factory=list)
    since: Optional[datetime] = None
    until: Optional[datetime] = None
    # Set only for a genuine two-period comparison ("this month vs last
    # month") - (label, start, end) per period, in the order named in the
    # question. since/until above still hold the UNION of both periods (so
    # existing retrieval needs no separate code path), while this tells
    # SynthesizeAnswer the real boundaries so it can bucket each fact by its
    # own (date:) annotation instead of guessing which period it belongs to.
    comparison_periods: Optional[List[Tuple[str, datetime, datetime]]] = None
    entity_types: List[str] = field(default_factory=list)
    results: Optional[SearchResults] = None
    facts: List[str] = field(default_factory=list)
    entities: List[str] = field(default_factory=list)
    messages: List[str] = field(default_factory=list)
    communities: List[str] = field(default_factory=list)
    # Set by ClassifyStructuredIntent when the question is a count/sum/
    # comparison/existence/enumeration that must be computed in code, never
    # guessed by an LLM reading a fact list - see structured/ package.
    structured_plan: Optional[Dict[str, Any]] = None
    # Set by RunStructuredQuery: the already-exact, code-computed result -
    # when present, SynthesizeAnswer only phrases it, never recomputes it.
    structured_result: Optional[Dict[str, Any]] = None
    answer: Optional[str] = None
    # Wi-Bots dispatch (WiBotsDispatch, PIPELINE's first step) - which
    # tool it decided this question needs, e.g. "wi-email.email_search",
    # or None if no tool applied. Set whenever FeatureFlags.
    # email_tools_shadow_enabled OR email_tools_enabled is on, regardless
    # of whether the bot was actually called - see QueryEvent.
    # shadow_tool_decision, which this feeds.
    shadow_tool_decision: Optional[str] = None
