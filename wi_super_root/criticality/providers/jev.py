"""Client for TypeSafe AI's Jev model (POST /v1/systemone, yes/no "noul"
questions): https://docs.typesafe.ai/api/system-one.md

User text may only go to the vendor's own host, so the base URL is checked
against a fixed list. No retries here: the caller falls back instead.
"""
import math
from typing import Any
from urllib.parse import urlsplit

import httpx

from .base import InvalidOutput, ProviderAnswer, ProviderError, ProviderTimeout

APPROVED_HOSTS = frozenset({"api.typesafe.ai"})
_RETRYABLE = frozenset({429, 500, 502, 503, 504, 529})


def check_base_url(base_url: str) -> str:
    parts = urlsplit(base_url)
    if parts.scheme != "https" or parts.netloc not in APPROVED_HOSTS:
        raise ValueError(f"JEV_BASE_URL must be https on one of {sorted(APPROVED_HOSTS)}")
    return base_url.rstrip("/")


def _probability(answer: object) -> float:
    value = answer.get("noul") if isinstance(answer, dict) and answer.get("type") == "noul" else None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise InvalidOutput("an answer is not a noul probability between 0 and 1")
    return float(value)


def _parse(body: object, questions: dict[str, Any]) -> ProviderAnswer:
    answers = body.get("answers") if isinstance(body, dict) else None
    if not isinstance(body, dict) or not isinstance(answers, dict):
        raise InvalidOutput("the response has no answers object")
    signals = {name: _probability(answers.get(name)) for name in questions}
    usage = body.get("usage")
    tokens = usage.get("input_tokens") if isinstance(usage, dict) else None
    return ProviderAnswer(signals=signals, model=str(body.get("model") or ""), input_tokens=tokens if isinstance(tokens, int) else 0)


class JevProvider:
    def __init__(
        self, api_key: str, base_url: str, timeout_seconds: float, transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._client = httpx.AsyncClient(base_url=check_base_url(base_url), timeout=timeout_seconds, transport=transport)

    async def ask(self, model: str, state: dict[str, Any], questions: dict[str, Any]) -> ProviderAnswer:
        if not self._api_key:
            raise ProviderError("JEV_API_KEY is not set")
        try:
            response = await self._client.post(
                "/v1/systemone",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={"model": model, "state": state, "questions": questions},
            )
        except httpx.TimeoutException as error:
            raise ProviderTimeout("Jev timed out", retryable=True) from error
        except httpx.HTTPError as error:
            raise ProviderError(f"Jev unreachable: {type(error).__name__}", retryable=True) from error
        if response.status_code != 200:
            # The body is not included: it may repeat what we sent.
            raise ProviderError(f"Jev returned HTTP {response.status_code}", retryable=response.status_code in _RETRYABLE)
        try:
            body = response.json()
        except ValueError as error:
            raise InvalidOutput("the response is not JSON") from error
        return _parse(body, questions)

    async def aclose(self) -> None:
        await self._client.aclose()
