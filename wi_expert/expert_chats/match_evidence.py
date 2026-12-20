"""The matcher's evidence check (matching plan step 3, owner 2026-12-20).

In the same single call that ranks experts (suggest.py), the model lists what
the user's problem needs and, for every expert it ranks, quotes that expert's
own description for each need. This module checks the quotes mechanically:

    every need has a quote, the quote is at least MIN_QUOTE characters, and
    it appears in that expert's text (the exact `match_text` the model saw)

An expert with a missing or invented quote is dropped. No answer, no needs or
an unreadable answer means no card: precision first, a wrong card is worse
than a missed one.

It decides nothing about relevance: no expert names, topics or word lists
(owner, 2026-12-20: no rule-based matching). The model judges what the
problem needs and what supports it; this only stops it from claiming
support that isn't in the expert's own words. Never log the needs or quotes.
"""
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

MAX_NEEDS = 4
# Long enough to be words, short enough that a real one-word quote ("fintech") still counts.
MIN_QUOTE = 4

_SAME = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                       "\u2013": "-", "\u2014": "-", "\u00a0": " "})
_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Compare text the way a reader would: case, spacing, curly quotes and dashes ignored."""
    return _SPACE.sub(" ", unicodedata.normalize("NFKC", text).translate(_SAME)).strip().lower()


@dataclass(frozen=True)
class Checked:
    """The model's ranked items whose quotes hold, and how many experts were dropped."""
    ranked: list[Any]
    needs: int
    dropped: int


def _needs(data: dict[str, Any]) -> int:
    needs = data.get("needs")
    if not isinstance(needs, list):
        return 0
    return min(sum(1 for n in needs if isinstance(n, str) and n.strip()), MAX_NEEDS)


def supported(item: Any, needs: int, text: str) -> bool:
    """Whether every need 1..needs has a quote found in `text` (normalized)."""
    evidence = item.get("evidence") if isinstance(item, dict) else None
    if not isinstance(evidence, list):
        return False
    source = normalize(text)
    met: set[int] = set()
    for quote in evidence:
        try:
            need, words = int(quote["need"]), normalize(str(quote["quote"]))
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= need <= needs and len(words) >= MIN_QUOTE and words in source:
            met.add(need)
    return len(met) == needs


def check(data: Any, texts: Sequence[str]) -> Checked:
    """Keep only the ranked experts whose evidence holds. `texts[i]` is what
    the model saw for expert i + 1. An item with a pick out of range is left
    for the ranking's own cleaning (suggest._ranked) to drop."""
    if not isinstance(data, dict) or not isinstance(data.get("ranked"), list):
        return Checked([], 0, 0)
    ranked, needs = data["ranked"], _needs(data)
    if needs == 0:
        return Checked([], 0, len(ranked))
    kept = []
    for item in ranked:
        try:
            index = int(item["pick"])
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= index <= len(texts) and supported(item, needs, texts[index - 1]):
            kept.append(item)
    return Checked(kept, needs, len(ranked) - len(kept))
