"""Pluggable LLM call surface behind the "Wi" persona.

The dc.html mockup calls `window.claude.complete()` and describes itself as a
"Demo mockup". This module keeps that spirit: `OfflineTemplateLLMClient` is
the default so the app is fully demoable with no API key, and
`AnthropicLLMClient` is a documented drop-in for a real model once a key is
configured (env var `ANTHROPIC_API_KEY`, model overridable via
`WI_AGENT_MODEL`, default `claude-opus-5`).
"""

import os
from abc import ABC, abstractmethod


class LLMClient(ABC):
    @abstractmethod
    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        """Return the assistant's reply text for a single-turn request."""


class OfflineTemplateLLMClient(LLMClient):
    """Deterministic, offline responder — no network, no API key required."""

    _TEMPLATES = {
        "day ahead": (
            "Here's what's ahead today.\n"
            "• 10:00am — Sync with Priya on the roadmap doc\n"
            "• 1:30pm — Lunch hold, no location set yet\n"
            "• 4:00pm — Call with the vendor about the renewal\n"
            "• Weather: warm and clear, good day to walk to the 4pm call\n"
            "• One bill is due tomorrow — the internet payment"
        ),
        "yesterday's recap": (
            "Yesterday wrapped up with most of your plan done.\n"
            "• The roadmap sync ran long but landed on a decision\n"
            "• You replied to 3 of 5 pending messages\n"
            "• The vendor call got rescheduled to today\n"
            "• No spending outside your usual pattern"
        ),
        "travel brief": (
            "Your upcoming trip is coming together.\n"
            "• Flights are booked, seat selection still open\n"
            "• Hotel confirmation is in your inbox, check-in matches your dates\n"
            "• Weather at the destination looks mild all week\n"
            "• One packing reminder: your adapter order hasn't shipped yet"
        ),
        "weekly meeting brief": (
            "Here's your week of meetings at a glance.\n"
            "• 3 recurring syncs, all confirmed\n"
            "• One new invite needs a response by end of day\n"
            "• Thursday looks the busiest — back-to-back from 10 to 2\n"
            "• Friday afternoon is still open"
        ),
        "monthly spending brief": (
            "Your spending this month is close to last month's.\n"
            "• Largest category: groceries and dining\n"
            "• One recurring subscription renewed automatically\n"
            "• You're slightly under budget for the month so far\n"
            "• No unusual or duplicate charges spotted"
        ),
        "pending payments brief": (
            "A couple of things need attention.\n"
            "• One bill is due in 3 days\n"
            "• A refund from an earlier return hasn't landed yet\n"
            "• Everything else on autopay is on track"
        ),
    }

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        key = user_prompt.strip().lower()
        for label, body in self._TEMPLATES.items():
            if label in key:
                return body
        return (
            "Here's a quick look based on what you asked.\n"
            "• I put together a plausible summary for this request\n"
            "• Connect a real model (set ANTHROPIC_API_KEY) for live answers\n"
            "• Everything here stays on your device either way"
        )


class AnthropicLLMClient(LLMClient):
    """Calls the real Anthropic Messages API. See skills/claude-api for SDK details."""

    def __init__(self, model: str | None = None):
        import anthropic

        self._client = anthropic.Anthropic()
        self._model = model or os.environ.get("WI_AGENT_MODEL", "claude-opus-5")

    def complete(self, system: str, user_prompt: str, max_tokens: int = 400) -> str:
        response = self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user_prompt}],
        )
        return "".join(block.text for block in response.content if block.type == "text")


def get_default_client() -> LLMClient:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return AnthropicLLMClient()
    return OfflineTemplateLLMClient()
