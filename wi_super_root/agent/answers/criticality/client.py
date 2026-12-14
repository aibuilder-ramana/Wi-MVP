"""Asks "how personally critical is this request?": in this process
(wi_super_root/criticality, when JEV_API_KEY is set here) or, until that
switch-over is done, over HTTP to the old wi-criticality service at
CRITICALITY_URL. Both answer the same JSON contract.

classify() never raises. Anything but a well-formed "ok" answer is an unknown
verdict, and the caller then does what it did before the service existed.
"""
import asyncio
import logging
import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

import httpx

from wi_common.security.service_auth import service_headers
from wi_super_root.config import get_settings
from wi_super_root.criticality import local

logger = logging.getLogger("wi_super_root.agent.criticality")

_BANDS = ("critical", "uncertain", "non_critical")
# The service's statuses, plus this client's own "unconfigured" and
# "unavailable". A closed set, so it is safe as a metric label.
_STATUSES = frozenset({"ok", "timeout", "provider_error", "invalid_output", "breaker_open"})


# One client for the process: building one loads the TLS certificates, which
# blocks the event loop, and idle connections can be reused.
_client: httpx.AsyncClient | None = None


def _shared_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient()
    return _client


async def aclose() -> None:
    """Closes the shared client and the in-process engine, at app shutdown."""
    global _client
    client, _client = _client, None
    if client is not None:
        await client.aclose()
    await local.aclose()


@dataclass(frozen=True)
class Verdict:
    request_id: str
    status: str = "unavailable"
    band: str = "unknown"
    score: float | None = None
    config_version: str = ""

    @property
    def suppresses(self) -> bool:
        """True only for a confident, successful "not critical"."""
        return self.status == "ok" and self.band == "non_critical"


def _verdict(request_id: str, body: object) -> Verdict:
    if not isinstance(body, dict) or body.get("status") not in _STATUSES:
        raise ValueError("not a classification response")
    version = str(body.get("config_version") or "")
    if body["status"] != "ok":
        return Verdict(request_id, str(body["status"]), config_version=version)
    band, score = body.get("band"), body.get("score")
    if band not in _BANDS or isinstance(score, bool) or not isinstance(score, int | float):
        raise ValueError("an ok response without a band and score")
    if not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError("score outside 0 to 1")
    return Verdict(request_id, "ok", str(band), float(score), version)


async def _post(url: str, payload: dict[str, object], timeout: float) -> object:
    response = await _shared_client().post(
        f"{url}/v1/classify", json=payload, headers=service_headers(), timeout=timeout,
    )
    response.raise_for_status()
    body: object = response.json()
    return body


async def classify(
    prompt: str, context: list[str], *, conversation: Sequence[tuple[str, str]] = (), summary: str = "",
    about_user: str = "",
) -> Verdict:
    """The verdict on `prompt`, given up to two earlier user messages (oldest
    first) and, for bundles that read them (criticality/v1.2), the agent's
    own window: `conversation` as (role, text) pairs, role "user" or "wi",
    the older-turns summary and what the user told Wi about themselves. All
    must already be filtered (criticality/context.py)."""
    request_id = str(uuid.uuid4())
    config = get_settings().criticality
    url = config.url.strip().rstrip("/")
    in_process = local.configured()
    if not in_process and not url:
        return Verdict(request_id, "unconfigured")
    payload: dict[str, object] = {
        "request_id": request_id,
        "classifier": "criticality",
        "prompt": prompt,
        "context": [{"role": "user", "text": text} for text in context],
        "conversation": [{"role": role, "text": text} for role, text in conversation],
        "summary": summary,
        "about_user": about_user,
    }
    timeout = config.timeout_ms / 1000
    try:
        async with asyncio.timeout(timeout):     # a total limit; httpx's is per network operation
            body = await local.classify(payload) if in_process else await _post(url, payload, timeout)
            return _verdict(request_id, body)
    except (TimeoutError, httpx.TimeoutException):
        logger.warning("criticality service timed out", extra={"request_id": request_id})
        return Verdict(request_id, "timeout")
    except Exception as error:  # noqa: BLE001 - logged below by type only: its text could repeat what was sent
        logger.warning(
            "criticality service unavailable", extra={"request_id": request_id, "error": type(error).__name__},
        )
        return Verdict(request_id, "unavailable")
