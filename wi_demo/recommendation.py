"""The one output shape every demo recommendation source (circle/, social.py,
anything added later) returns - a predefined, fixed contract so the
retrieval/ranking logic inside either source can be rewritten freely
without ever needing to change how wi_demo/pipeline.py (or wi_super
root's demo branch) consumes the result.

addendum is pre-formatted plain text, ready to append directly onto the
main answer - "" (never None) means nothing worth adding, so a caller
never needs a None-check before concatenating. kind/finalists/candidates
carry the raw data a carousel-aware caller (wi_super_root/agent/
meta_webhook.py) needs to build a WhatsApp carousel instead of plain
text - a caller that doesn't care about carousels (wi_demo's own
standalone flow) can ignore them and just use addendum.
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class RecommendationResult:
    addendum: str = ""
    kind: str = ""  # "circle_people" | "circle_external" | "social" | ""
    finalists: List[Dict[str, Any]] = field(default_factory=list)  # raw Circle ctx.finalists, only when kind=="circle_people"
    candidates: List[Dict[str, Any]] = field(default_factory=list)  # raw Social candidate dicts, only when kind=="social"
