"""A provider for tests: answers from a fixed table, no network."""
import asyncio
from collections.abc import Callable
from typing import Any

from .base import ProviderAnswer


class FakeProvider:
    def __init__(
        self,
        probability: float | Callable[[str], float] = 0.9,
        *,
        error: Exception | None = None,
        delay_seconds: float = 0.0,
    ) -> None:
        """`probability` answers every question; a function of the prompt
        lets a test score examples differently."""
        self.probability = probability
        self.error = error
        self.delay_seconds = delay_seconds
        self.calls: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        self.closed = False

    async def ask(self, model: str, state: dict[str, Any], questions: dict[str, Any]) -> ProviderAnswer:
        self.calls.append((model, state, questions))
        if self.delay_seconds:
            await asyncio.sleep(self.delay_seconds)
        if self.error is not None:
            raise self.error
        value = self.probability(state["prompt"]) if callable(self.probability) else self.probability
        return ProviderAnswer(signals=dict.fromkeys(questions, value), model=model, input_tokens=100)

    async def aclose(self) -> None:
        self.closed = True
