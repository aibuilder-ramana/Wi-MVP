"""classify(): ask Jev about one request and band the answer. It never
raises: every failure is a response with the band "unknown"."""
import asyncio
import hashlib
import hmac
import logging
import time
from dataclasses import dataclass, field

from llm_gateway import budget, credits
from llm_gateway.usage import Feature, LLMUsage

from . import telemetry
from .breaker import CircuitBreaker
from .bundle import Bundle
from .contract import ClassifyRequest, ClassifyResponse, Status
from .policy import band_for, combine
from .providers.base import InvalidOutput, Provider, ProviderTimeout

logger = logging.getLogger("wi_super_root.criticality.engine")

SELF_CHECK_PROMPT = "Self-check: what is two plus two?"


@dataclass(frozen=True)
class _Result:
    status: Status
    score: float | None = None
    signals: dict[str, float] = field(default_factory=dict)
    model: str | None = None


class Engine:
    def __init__(
        self, bundle: Bundle, provider: Provider, breaker: CircuitBreaker, timeout_seconds: float, log_hmac_key: str = "",
    ) -> None:
        self.bundle = bundle
        self._provider = provider
        self._breaker = breaker
        self._timeout = timeout_seconds
        self._hmac_key = log_hmac_key.encode()

    async def classify(self, request: ClassifyRequest) -> ClassifyResponse:
        started = time.monotonic()
        try:
            result = await self._ask(request)
        except budget.LLMBudgetExceeded:
            raise
        except Exception:
            logger.error("classification failed", exc_info=True, extra={"request_id": str(request.request_id)})
            result = _Result("provider_error")
        elapsed = time.monotonic() - started
        response = ClassifyResponse(
            request_id=request.request_id,
            status=result.status,
            band=band_for(result.score, self.bundle.thresholds),
            score=result.score,
            signals=result.signals,
            config_version=self.bundle.version,
            model=result.model,
            latency_ms=int(elapsed * 1000),
        )
        self._record(request, response)
        return response

    async def self_check(self) -> Status:
        """Asks about a made-up request through the live bundle, provider and
        timeout. Not counted as a request, and leaves the breaker alone."""
        state, questions = self.bundle.build_request(SELF_CHECK_PROMPT, [])
        return (await self._call(state, questions)).status

    async def _ask(self, request: ClassifyRequest) -> _Result:
        if not self._breaker.allow():
            return _Result("breaker_open")
        state, questions = self.bundle.build_request(
            request.prompt, [message.text for message in request.context],
            conversation=[(message.role, message.text) for message in request.conversation],
            summary=request.summary, about_user=request.about_user,
        )
        started = time.monotonic()
        result = await self._call(state, questions)
        telemetry.provider_duration.record(
            time.monotonic() - started, {"status": result.status, "model": self.bundle.model},
        )
        if result.status == "ok":
            self._breaker.success()
        else:
            self._breaker.failure()
        return result

    async def _call(self, state: dict[str, object], questions: dict[str, object]) -> _Result:
        try:
            await asyncio.to_thread(budget.ensure_within_budget)
            async with asyncio.timeout(self._timeout):
                answer = await self._provider.ask(self.bundle.model, state, questions)
            payer = credits.current()
            await asyncio.to_thread(budget.record_usage, answer.model or self.bundle.model, answer.input_tokens,
                                    usage=LLMUsage(Feature.CRITICALITY, payer.payer if payer else None))
            telemetry.input_tokens.add(answer.input_tokens, {"model": self.bundle.model})
            score = combine(self.bundle.scoring, answer.signals)
        except budget.LLMBudgetExceeded:
            raise
        except (TimeoutError, ProviderTimeout):
            return _Result("timeout")
        except (InvalidOutput, KeyError):
            logger.warning("unusable answer from the provider", exc_info=True)
            return _Result("invalid_output")
        except Exception:
            logger.warning("provider call failed", exc_info=True)
            return _Result("provider_error")
        return _Result("ok", score, answer.signals, answer.model)

    def _record(self, request: ClassifyRequest, response: ClassifyResponse) -> None:
        labels = {"status": response.status, "band": response.band, "config_version": response.config_version}
        telemetry.requests.add(1, labels)
        telemetry.breaker_open.set(int(self._breaker.is_open))
        extra: dict[str, object] = {
            **labels, "request_id": str(request.request_id), "score": response.score,
            "model": response.model, "latency_ms": response.latency_ms,
        }
        if self._hmac_key:   # lets repeats of one prompt be recognised without storing it
            extra["prompt_hash"] = hmac.new(self._hmac_key, request.prompt.encode(), hashlib.sha256).hexdigest()[:16]
        logger.info("classified", extra=extra)
