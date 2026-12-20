"""The matcher's reply and its evidence check (matching plan step 3, owner 2026-12-20).

In the one call that ranks experts (suggest.py), the model lists what the
user's problem needs and, for every expert it ranks, quotes that expert's own
words for each need. This module reads that reply and checks it:

    parse()      the reply, strictly: 0-MAX_NEEDS non-empty needs (at least one
                 when anyone is ranked), at most MAX_RANKED experts, each listed
                 once, fit 0-1, need numbers in range. Anything else is None -
                 a failed match (no card, no "no expert" note), never trimmed
                 into something that looks valid.
    supported()  every need has a quote of at least MIN_QUOTE characters found
                 in the expert's `evidence_text`: only what the expert wrote
                 (headline, topics, About) - never their name or the generated
                 match document, which can't be evidence of itself.

It decides nothing about relevance: no expert names, topics or word lists
(owner, 2026-12-20: no rule-based matching). The model judges what the
problem needs and what supports it; this only stops it claiming support that
isn't in the expert's own words. Never log the needs or quotes.
"""
import re
import unicodedata

from pydantic import BaseModel, ValidationError

MAX_NEEDS = 4
MAX_RANKED = 3
MAX_REASON_WORDS = 18
# Long enough to be words, short enough that a real one-word quote ("fintech") still counts.
MIN_QUOTE = 4

_SAME = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                       "\u2013": "-", "\u2014": "-", "\u00a0": " "})
_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Compare text the way a reader would: case, spacing, curly quotes and dashes ignored."""
    return _SPACE.sub(" ", unicodedata.normalize("NFKC", text).translate(_SAME)).strip().lower()


class Evidence(BaseModel):
    need: int
    quote: str


class Ranked(BaseModel):
    pick: int
    fit: float
    reason: str
    evidence: list[Evidence]


class Reply(BaseModel):
    needs: list[str]
    ranked: list[Ranked]


def parse(raw: str, candidates: int) -> Reply | None:
    """The model's reply when it is well formed, else None (see the module doc)."""
    try:
        reply = Reply.model_validate_json(raw)
    except ValidationError:
        return None
    needs = len(reply.needs)
    picks = [r.pick for r in reply.ranked]
    if (needs > MAX_NEEDS or any(not n.strip() for n in reply.needs)
            or (reply.ranked and needs == 0) or len(reply.ranked) > MAX_RANKED
            or len(set(picks)) != len(picks) or any(not 1 <= p <= candidates for p in picks)):
        return None
    for r in reply.ranked:
        if not 0 <= r.fit <= 1 or any(not 1 <= e.need <= needs for e in r.evidence):
            return None
    return reply


def supported(ranked: Ranked, needs: int, evidence_text: str) -> bool:
    """Whether every need 1..needs has a quote found in the expert's own words."""
    source = normalize(evidence_text)
    met = {e.need for e in ranked.evidence if len(q := normalize(e.quote)) >= MIN_QUOTE and q in source}
    return len(met) == needs


def short_reason(reason: str) -> str:
    """The card's line, at most MAX_REASON_WORDS words whatever the model wrote."""
    return " ".join(reason.split()[:MAX_REASON_WORDS])
