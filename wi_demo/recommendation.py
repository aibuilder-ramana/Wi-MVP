"""The one output shape every demo recommendation source (circle.py,
social.py, anything added later) returns - a predefined, fixed contract
so the retrieval/ranking logic inside either source can be rewritten
freely without ever needing to change how wi_demo/pipeline.py (or
wi_super_root's early demo branch) merges results into the final answer.

addendum is pre-formatted, ready to append directly onto the main
answer - "" (never None) means nothing worth adding, so a caller never
needs a None-check before concatenating.
"""
from dataclasses import dataclass


@dataclass
class RecommendationResult:
    addendum: str = ""
