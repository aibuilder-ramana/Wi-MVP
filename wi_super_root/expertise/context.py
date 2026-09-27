"""Shared state every expertise-recommendation step reads/writes - mirrors
wi_super_root.query.context.QueryContext, a fully separate pipeline from
the one that answers the question itself (see __init__.py).

A step marks the pipeline finished by setting `addendum` (even to "" for
"nothing worth recommending") - is_recommendation_relevant checks this,
same short-circuit pattern QueryContext/IngestionContext both use.
"""
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ExpertiseContext:
    user_id: uuid.UUID
    question: str
    is_relevant: Optional[bool] = None
    resolved_topics: List[Dict[str, Any]] = field(default_factory=list)
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    finalists: List[Dict[str, Any]] = field(default_factory=list)
    context_pack: Optional[Dict[str, Any]] = None
    addendum: Optional[str] = None
