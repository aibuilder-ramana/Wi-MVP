"""The one output shape every recommendation source (circle/, expert.py,
anything added later) returns - a predefined, fixed contract so the
retrieval/ranking logic inside either source can be rewritten freely
without ever needing to change how whatsapp/turns.py consumes the result.

addendum is pre-formatted plain text, ready to append directly onto the
main answer - "" (never None) means nothing worth adding, so a caller
never needs a None-check before concatenating. kind/finalists/candidates
carry the raw data a carousel-aware caller (wi_super_root/agent/
whatsapp/webhook.py) needs to build a WhatsApp carousel instead of plain
text - a caller that doesn't care about carousels can ignore them and
just use addendum.
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class RecommendationResult:
    addendum: str = ""
    kind: str = ""  # "circle_people" | "circle_external" | "expert" | ""
    finalists: list[dict[str, Any]] = field(default_factory=list)  # raw Circle ctx.finalists, only when kind=="circle_people"
    candidates: list[dict[str, Any]] = field(default_factory=list)  # Wi Expert cards ({"token", "expert_id", "reason"}), only when kind=="expert"
