"""Chaquopy entry points — the only module Kotlin calls into directly.

From Kotlin (see mobile/android/app/.../ai/PythonBridge.kt):
    Python.getInstance().getModule("wi_agent.api").callAttr("run_brief", key, userName)

Keeping the call surface to plain strings (not Python-specific types) keeps
the Kotlin side simple and avoids coupling it to this package's internals.
"""

from . import briefs, llm_client, system_prompt

_client = None


def _get_client() -> llm_client.LLMClient:
    global _client
    if _client is None:
        _client = llm_client.get_default_client()
    return _client


def run_brief(brief_key: str, user_name: str) -> str:
    """Run one of the fixed briefs (day/recap/travel/meeting/spending/payments)."""
    if brief_key not in briefs.BRIEFS:
        raise ValueError(f"unknown brief key: {brief_key}")
    system = system_prompt.build_system_prompt(user_name)
    reply = _get_client().complete(system, briefs.BRIEFS[brief_key])
    return briefs.clean_markdown(reply)


def run_custom_brief(name: str, instructions: str, sources_csv: str, cadence: str, user_name: str) -> str:
    """Run a user-created brief (see the gallery's "Brew a brief" form)."""
    sources = [s.strip() for s in sources_csv.split(",") if s.strip()]
    prompt = briefs.build_custom_brief_prompt(instructions, sources, cadence, name)
    system = system_prompt.build_system_prompt(user_name)
    reply = _get_client().complete(system, prompt)
    return briefs.clean_markdown(reply)
