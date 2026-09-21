"""Shared state every query pipeline step reads/writes.

Nothing here is private to one step - that's the point, it's how a later
step can use what an earlier one found without the two being wired
directly to each other. A step marks the pipeline finished by setting
`answer`; answer_query (see __init__.py) stops as soon as that happens.
"""
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

from graphiti_core.search.search_config import SearchResults


@dataclass
class QueryContext:
    user_id: uuid.UUID
    question: str
    intent: str = ""
    keywords: List[str] = field(default_factory=list)
    since: Optional[datetime] = None
    until: Optional[datetime] = None
    entity_types: List[str] = field(default_factory=list)
    results: Optional[SearchResults] = None
    facts: List[str] = field(default_factory=list)
    entities: List[str] = field(default_factory=list)
    messages: List[str] = field(default_factory=list)
    communities: List[str] = field(default_factory=list)
    answer: Optional[str] = None
