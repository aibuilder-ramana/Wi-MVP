"""Standard USD per million tokens. Versions are stored with measured calls.

Sources: developers.openai.com/api/docs/pricing (plus the mini-transcribe
model card), platform.claude.com/docs/en/about-claude/pricing, typesafe.ai/pricing.
"""
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from .credits import mode, setting

PRICE_TABLE_VERSION = "2026-12-31"
# Uncached input, output, cached input. Only exact names and dated revisions.
RATES = {
    "gpt-6-luna": (.10, .50, .01),
    "gpt-4o-mini-transcribe": (1.25, 5, 0),
    "gpt-4o-mini": (.15, .60, .075),
    "gpt-4o": (2.50, 10, 1.25),
    "gpt-4.1-nano": (.10, .40, .025),
    "gpt-4.1-mini": (.40, 1.60, .10),
    "gpt-4.1": (2, 8, .50),
    "gpt-5-nano": (.05, .40, .005),
    "gpt-5-mini": (.25, 2, .025),
    "gpt-5-search-api": (1.25, 10, .125),
    "gpt-5": (1.25, 10, .125),
    "o4-mini": (1.10, 4.40, .275),
    "o3": (2, 8, .50),
    "text-embedding-3-small": (.02, 0, 0),
    "text-embedding-3-large": (.13, 0, 0),
    "claude-haiku-4-5": (1, 5, .10),
    "claude-sonnet-4": (3, 15, .30),
    "claude-sonnet-4-5": (3, 15, .30),
    "claude-sonnet-4-6": (3, 15, .30),
    "claude-sonnet-5": (2, 10, .20),
    "claude-opus-4-6": (5, 25, .50),
    "jev-1.14.0": (.042, 0, 0),
}
PRICES_PER_MILLION = {key: (float(row[0]), float(row[1])) for key, row in RATES.items()}
UNKNOWN_MODEL_PRICE = (5.0, 15.0)  # global guard estimate only


def sku(model: str) -> str:
    return re.sub(r"-(?:\d{4}-\d\d-\d\d|\d{8})$", "", model.lower())


def validate() -> None:
    if mode() == "off":
        return
    for name in ("AGENT_LLM_MODEL", "AGENT_LLM_FAST_MODEL", "EXPERT_LLM_MODEL", "EXPERT_TRANSCRIBE_MODEL",
                 "EXPERT_TWIN_MODEL", "LLM_MODEL", "LLM_EXTRACTION_MODEL", "LLM_FAST_MODEL", "LLM_SEARCH_MODEL",
                 "OPENAI_EMBEDDING_MODEL"):
        model = os.getenv(name, "").strip()
        if model and sku(model) not in RATES:
            raise ValueError(f"No Wi Credits price for {name}={model}")
    if setting("EXPERT_TOTAL", 500) < setting("WELCOME", 200):
        raise ValueError("Expert entitlement is below the user grant")
    setting("REQUEST_CAP", 25)
    setting("LOW", 20)


def field(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


@dataclass(frozen=True)
class Details:
    cached: int = 0
    writes: int = 0
    hour: int = 0
    audio: int = 0


def details(meta: Any) -> Details:
    tokens = field(meta, "prompt_tokens_details") or field(meta, "input_token_details") or field(meta, "input_tokens_details")
    creation = field(meta, "cache_creation")
    return Details(
        field(tokens, "cached_tokens") or field(tokens, "cache_read") or field(meta, "cache_read_input_tokens") or 0,
        field(tokens, "cache_creation") or field(meta, "cache_creation_input_tokens") or 0,
        field(creation, "ephemeral_1h_input_tokens") or 0,
        field(tokens, "audio_tokens") or 0,
    )


NO_DETAILS = Details()   # frozen, so one shared default is safe


def cost(model: str, inputs: int, outputs: int, counts: Details = NO_DETAILS) -> Decimal:
    key = sku(model)
    rates = RATES.get(key, (*UNKNOWN_MODEL_PRICE, 0))
    normal, output, cached = (Decimal(str(value)) for value in rates)
    # Inputs include reads, writes and audio. Output includes reasoning.
    ordinary = max(0, inputs - counts.cached - counts.writes - counts.audio)
    writes = Decimal("1.25") * (counts.writes - counts.hour) + 2 * counts.hour
    total = (ordinary + writes) * normal + counts.cached * cached + outputs * output + counts.audio * 3
    return total / 1_000_000
