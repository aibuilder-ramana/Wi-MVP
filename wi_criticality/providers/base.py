"""What the engine needs from a decision model."""
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ProviderAnswer:
    signals: dict[str, float]   # question name -> probability of "yes"
    model: str                  # the version that actually answered
    input_tokens: int


class ProviderError(Exception):
    """The provider could not be reached or refused the call."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class ProviderTimeout(ProviderError):
    pass


class InvalidOutput(ProviderError):
    """The provider answered with something other than what was asked for."""


class Provider(Protocol):
    async def ask(self, model: str, state: dict[str, Any], questions: dict[str, Any]) -> ProviderAnswer: ...

    async def aclose(self) -> None: ...
