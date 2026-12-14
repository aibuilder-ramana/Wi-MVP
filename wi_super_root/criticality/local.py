"""The criticality check run inside wi-super-root.

Until 2026-12-14 this package was the wi-criticality service and the agent
reached it over HTTP (POST /v1/classify). It now runs in the agent's process:
the same bundles, engine, breaker and redaction, with no network hop and no
service token. The agent's client (agent/answers/criticality/client.py) calls
classify() here whenever JEV_API_KEY is set on wi-super-root, and keeps calling
CRITICALITY_URL otherwise, so the switch-over is one change of variables.

Configured by the same variables the service read (config.py): JEV_API_KEY,
JEV_BASE_URL, JEV_TIMEOUT_MS, CRITICALITY_BUNDLE, CRITICALITY_BREAKER_*,
CRITICALITY_LOG_HMAC_KEY.
"""
import logging

from .breaker import CircuitBreaker
from .bundle import load_bundle
from .config import get_settings
from .contract import ClassifyRequest
from .engine import Engine
from .providers import JevProvider

logger = logging.getLogger("wi_super_root.criticality")

_engine: Engine | None = None
_provider: JevProvider | None = None


def configured() -> bool:
    """True once wi-super-root holds the Jev key: classify in this process."""
    return bool(get_settings().jev_api_key.strip())


def engine() -> Engine:
    """The process's one engine, built on first use. An invalid bundle or
    JEV_BASE_URL raises here; server.py builds it at startup, so a bad release
    fails to start instead of answering "unknown" for ever."""
    global _engine, _provider
    if _engine is None:
        settings = get_settings()
        bundle = load_bundle(settings.bundle)
        timeout = settings.jev_timeout_ms / 1000
        _provider = JevProvider(settings.jev_api_key, settings.jev_base_url, timeout)
        _engine = Engine(
            bundle, _provider, CircuitBreaker(settings.breaker_failures, settings.breaker_cooldown_seconds), timeout,
            settings.log_hmac_key,
        )
        logger.info("criticality engine ready", extra={"config_version": bundle.version, "model": bundle.model})
    return _engine


async def classify(payload: dict[str, object]) -> dict[str, object]:
    """One classification: the request and answer bodies of the old
    POST /v1/classify, so the client reads them exactly as before."""
    request = ClassifyRequest.model_validate(payload)
    answer = await engine().classify(request)
    body: dict[str, object] = answer.model_dump(mode="json")
    return body


async def aclose() -> None:
    """Closes the Jev connection, at shutdown."""
    global _engine, _provider
    provider, _engine, _provider = _provider, None, None
    if provider is not None:
        await provider.aclose()
