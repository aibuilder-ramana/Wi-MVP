"""One small LLM call per email: ignore / notify / respond, plus urgent.

Goes through llm_gateway's client, so the daily budget applies
(llm_gateway/budget.py). The prompt is vendored from LangChain's Executive
AI Assistant (agent/vendor/executive_ai_assistant).
"""
import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from wi_common.config import get_settings
from wi_common.db.models import TriageDecision

from ..vendor.executive_ai_assistant.triage import PROMPT_VERSION, system_prompt

logger = logging.getLogger("wi_super_root.triage.classify")

JSON_MODE = {"type": "json_object"}
MAX_TOKENS = 40
# The cleaned email is usually far shorter; this only bounds the cost of a
# rare huge one. The decision rarely depends on the tail of a long email.
MAX_EMAIL_CHARS = 8000
SUPPORTED_PROVIDERS = ("openai", "anthropic")

Complete = Callable[[str, str], Awaitable[str]]


@dataclass(frozen=True)
class Triage:
    decision: str
    urgent: bool


def config_problem() -> Optional[str]:
    cfg = get_settings().llm
    if cfg.provider not in SUPPORTED_PROVIDERS:
        return f"LLM_PROVIDER is {cfg.provider!r}; triage needs one of {', '.join(SUPPORTED_PROVIDERS)}"
    if not cfg.model:
        return "LLM_MODEL is not set"
    if not cfg.api_key:
        return f"the API key for provider {cfg.provider!r} is not set"
    return None


def model_name() -> str:
    return get_settings().llm.model


async def complete(system: str, user: str) -> str:
    from llm_gateway.clients import build_client

    cfg = get_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
    return await asyncio.to_thread(client.complete, system, user, MAX_TOKENS, JSON_MODE, 0.0)


def parse(raw: str) -> Triage:
    """The model's JSON answer. Anything unusable becomes notify (the
    prompt's own rule: when unsure, tell the user rather than hide it)."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("triage answer was not JSON; defaulting to notify")
        return Triage(TriageDecision.NOTIFY, False)
    if not isinstance(data, dict):
        return Triage(TriageDecision.NOTIFY, False)
    decision = str(data.get("decision", "")).strip().lower()
    if decision not in TriageDecision.ALL:
        logger.warning("triage answer had an unknown decision; defaulting to notify")
        decision = TriageDecision.NOTIFY
    return Triage(decision, data.get("urgent") is True)


async def classify(content: str, user_name: str, llm: Complete = complete) -> Triage:
    return parse(await llm(system_prompt(user_name), content[:MAX_EMAIL_CHARS]))


__all__ = ["Triage", "classify", "parse", "config_problem", "model_name", "complete", "PROMPT_VERSION"]
