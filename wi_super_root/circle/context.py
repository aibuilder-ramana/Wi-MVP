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
    # name -> short "why recommended" reason, same data the text addendum
    # is built from (see step07_write_recommendation.py) - lets a caller
    # wanting per-person data (a WhatsApp carousel card) use the real
    # grounded reason directly instead of re-parsing ctx.addendum's prose.
    card_blurbs: Dict[str, str] = field(default_factory=dict)
    # "people" (WriteRecommendation wrote real names from the network) or
    # "external_fallback" (SuggestExternalFallback suggested an outside
    # resource instead) - lets the caller (main.py) word these two cases
    # differently: real names get a "People who might help" header, an
    # external suggestion reads as part of the main answer instead, since
    # calling a platform suggestion "people who might help" is misleading.
    addendum_kind: Optional[str] = None
