"""Daily spend cap for every LLM and embedding call Wi makes.

One counter per UTC day in Postgres (llm_daily_spend), shared by every
service and replica. Before each call, ensure_within_budget() refuses it
once today's spend has reached LLM_DAILY_BUDGET_USD (default $10). After
each call, record_usage() adds that call's cost, worked out from the token
counts the provider returned and the price table below.

The cap is approximate by design: calls already in flight when the limit
is reached still finish, so a day can end slightly over it. If the
database can't be reached, the check lets calls through and logs an error
(the app can't work without its database anyway); missing usage data is
never a reason to block.

Hooked in at: OpenAIChatLLMClient / AnthropicLLMClient (llm_client.py),
OpenAI embeddings (embeddings.py), and BudgetCallback for LangChain chat
models (the WhatsApp agent, the LinkedIn extractor).
"""
import logging
import os
import threading
import uuid
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from opentelemetry import trace
from opentelemetry.metrics import CallbackOptions, Observation

from llm_gateway import credits, pricing
from llm_gateway.pricing import PRICES_PER_MILLION, UNKNOWN_MODEL_PRICE
from llm_gateway.telemetry import get_meter
from llm_gateway.usage import LLMUsage

if TYPE_CHECKING:
    from psycopg2.extensions import connection as PgConnection

logger = logging.getLogger("llm_gateway.budget")

DEFAULT_DAILY_BUDGET_USD = 10.0

class LLMBudgetExceeded(RuntimeError):
    """Today's LLM spend has reached LLM_DAILY_BUDGET_USD."""


def daily_budget_usd() -> float:
    try:
        return float(os.environ.get("LLM_DAILY_BUDGET_USD", DEFAULT_DAILY_BUDGET_USD))
    except ValueError:
        return DEFAULT_DAILY_BUDGET_USD


def price_for(model: str) -> tuple[float, float]:
    return PRICES_PER_MILLION.get(pricing.sku(model or ""), UNKNOWN_MODEL_PRICE)


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = price_for(model)
    return (max(input_tokens, 0) * price_in + max(output_tokens, 0) * price_out) / 1_000_000


# --------------------------------------------------------------- storage

_lock = threading.Lock()
_conn: "PgConnection | None" = None


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "")
    return url.replace("postgresql+asyncpg://", "postgresql://").replace("postgresql+psycopg2://", "postgresql://")


def _connection() -> "PgConnection":
    global _conn
    if _conn is None or _conn.closed:
        import psycopg2

        _conn = psycopg2.connect(_database_url(), connect_timeout=5)
        _conn.autocommit = True
    return _conn


def _execute(sql: str, params: tuple[object, ...] | Mapping[str, object]) -> tuple[Any, ...] | None:
    """Runs one statement on this process's shared connection, reconnecting
    once if it has dropped."""
    global _conn
    with _lock:
        for attempt in (1, 2):
            try:
                with _connection().cursor() as cur:
                    cur.execute(sql, params)
                    return cur.fetchone() if cur.description else None
            except Exception:
                _conn = None
                if attempt == 2:
                    raise
    return None


def _today() -> date:
    return datetime.now(UTC).date()


def spent_today() -> float:
    row = _execute("SELECT cost_usd FROM llm_daily_spend WHERE day = %s", (_today(),))
    return float(row[0]) if row else 0.0


TASK_MESSAGE = ("This one needed more work than I can do in a single message, so I stopped before finishing. "
                "You haven't been charged. Try asking it in smaller parts, one question at a time.")
DAILY_MESSAGE = ("Wi is very busy right now and has paused new answers for a little while. "
                 "Please try again later. You haven't been charged.")


class TaskLimitReached(LLMBudgetExceeded):
    """The current task alone is over budget."""


def refusal_message(code: str) -> str:
    return TASK_MESSAGE if code == "task_limit" else DAILY_MESSAGE


def check_request_cap(req: credits.CreditRequest) -> None:
    with req.lock:
        if req.spent < credits.setting("REQUEST_CAP", 25):
            return
        shadow = credits.mode_for(req.payer) == "shadow"
        if not req.limit_logged:
            req.limit_logged = True
            labels = {"feature": req.feature or "unknown", "mode": credits.mode_for(req.payer)}
            _limits.add(1, labels)
            logger.warning("Task would hit limit" if shadow else "Task limit reached",
                           extra={**labels, "request_id": str(req.request_id)})
        if not shadow:
            req.blocked = True
            req.refusal = "task_limit"
            raise TaskLimitReached(TASK_MESSAGE)


def ensure_within_budget() -> None:
    req = credits.current()
    if req:
        check_request_cap(req)
    if not _database_url():
        return
    budget = daily_budget_usd()
    try:
        spent = spent_today()
    except Exception:
        logger.error("LLM budget check failed; allowing the call", exc_info=True)
        return
    if spent >= budget:
        if req:
            req.blocked = True
            req.refusal = "daily_budget"
        logger.error("LLM daily budget reached; refusing call", extra={"spent_usd": round(spent, 4), "budget_usd": budget})
        _refused.add(1)
        raise LLMBudgetExceeded(f"Daily LLM budget of ${budget:.2f} reached (spent ${spent:.2f} today)")


_meter = get_meter("wi.llm")
_tokens = _meter.create_counter("wi.llm.tokens", unit="{token}", description="LLM tokens, by feature, model and direction")
_cost = _meter.create_counter("wi.llm.cost", unit="{USD}", description="Estimated LLM spend in US dollars, by feature and model")
_calls = _meter.create_counter("wi.llm.calls", unit="{call}", description="LLM calls, by feature and model")
_limits = _meter.create_counter("wi.credits.task_limit", unit="{task}")
_refused = _meter.create_counter("wi.llm.budget.refused", unit="{call}", description="Calls refused by the daily budget")


def _observe_budget(_options: CallbackOptions) -> Iterable[Observation]:
    yield Observation(daily_budget_usd(), {"kind": "limit"})
    if _database_url():
        try:
            yield Observation(spent_today(), {"kind": "spent"})
        except Exception:
            logger.warning("LLM budget gauge could not read today's spend", exc_info=True)


_meter.create_observable_gauge(
    "wi.llm.budget", callbacks=[_observe_budget], unit="{USD}", description="Today's LLM spend and the daily limit, in US dollars",
)

# One statement, so the daily total and the per-user row always agree.
# llm_usage's unique index is NULLS NOT DISTINCT, so rows with no user
# (scripts, system jobs) are counted together too.
_RECORD_SQL = (
    "WITH usage AS ("
    " INSERT INTO llm_usage (day, user_id, feature, model, calls, input_tokens, output_tokens, cost_usd, updated_at)"
    " VALUES (%(day)s, %(user_id)s, %(feature)s, %(model)s, 1, %(input)s, %(output)s, %(cost)s, now())"
    " ON CONFLICT (day, user_id, feature, model) DO UPDATE SET"
    " calls = llm_usage.calls + 1,"
    " input_tokens = llm_usage.input_tokens + EXCLUDED.input_tokens,"
    " output_tokens = llm_usage.output_tokens + EXCLUDED.output_tokens,"
    " cost_usd = llm_usage.cost_usd + EXCLUDED.cost_usd,"
    " updated_at = now()"
    ") "
    "INSERT INTO llm_daily_spend (day, cost_usd, calls, updated_at) VALUES (%(day)s, %(cost)s, 1, now()) "
    "ON CONFLICT (day) DO UPDATE SET cost_usd = llm_daily_spend.cost_usd + EXCLUDED.cost_usd, "
    "calls = llm_daily_spend.calls + 1, updated_at = now() RETURNING cost_usd"
)


# Commit the measured child with both rollups. A transport-level replay of
# this statement after an ambiguous commit must not insert or count it twice.
_CALL_SQL = """
WITH logged AS (
    INSERT INTO credit_transactions
        (user_id, kind, request_id, channel, activity, feature, model, input_tokens,
         cached_tokens, cache_write_tokens, audio_tokens, output_tokens, cost_usd, price_version, reference)
    VALUES (%(payer)s, 'call', %(request_id)s, %(channel)s, %(activity)s, %(feature)s, %(model)s,
            %(input)s, %(cached)s, %(writes)s, %(audio)s, %(output)s, %(cost)s, %(version)s, %(reference)s)
    ON CONFLICT DO NOTHING RETURNING id
), usage AS (
    INSERT INTO llm_usage (day, user_id, feature, model, calls, input_tokens, output_tokens, cost_usd, updated_at)
    SELECT %(day)s, %(user_id)s, %(feature)s, %(model)s, 1, %(input)s, %(output)s, %(cost)s, now() FROM logged
    ON CONFLICT (day, user_id, feature, model) DO UPDATE SET
        calls = llm_usage.calls + 1, input_tokens = llm_usage.input_tokens + EXCLUDED.input_tokens,
        output_tokens = llm_usage.output_tokens + EXCLUDED.output_tokens,
        cost_usd = llm_usage.cost_usd + EXCLUDED.cost_usd, updated_at = now()
)
INSERT INTO llm_daily_spend (day, cost_usd, calls, updated_at)
SELECT %(day)s, %(cost)s, 1, now() FROM logged
ON CONFLICT (day) DO UPDATE SET cost_usd = llm_daily_spend.cost_usd + EXCLUDED.cost_usd,
    calls = llm_daily_spend.calls + 1, updated_at = now() RETURNING cost_usd
"""


def record_provider(model: str, meta: Any, usage: LLMUsage, estimate: int = 0) -> None:
    """Normalize raw provider input to inclusive counts. Never bill a token estimate."""
    inputs = pricing.field(meta, "prompt_tokens")
    if inputs is None:
        inputs = pricing.field(meta, "input_tokens")
    outputs = pricing.field(meta, "completion_tokens") or pricing.field(meta, "output_tokens") or 0
    if inputs is None:
        if credits.mode() == "off":
            return
        with credits.platform_paid():
            record_usage(model, estimate, 0, usage=usage)
        return
    counts = pricing.details(meta)
    if model.startswith("claude-"):
        inputs += counts.cached + counts.writes
    if counts == pricing.Details():
        record_usage(model, inputs, outputs, usage=usage)
    else:
        record_usage(model, inputs, outputs, usage=usage, counts=counts)


def record_usage(model: str, input_tokens: int, output_tokens: int = 0, *,
                 usage: LLMUsage, counts: pricing.Details | None = None) -> float:
    counts = counts or pricing.Details()
    inputs, outputs = max(input_tokens or 0, 0), max(output_tokens or 0, 0)
    if model.startswith("gpt-4o-mini-transcribe") and not counts.audio:
        from dataclasses import replace
        counts = replace(counts, audio=inputs)
    return _record(model, inputs, outputs, pricing.cost(model, inputs, outputs, counts), usage, counts)


def record_service_cost(service: str, cost_usd: float | Decimal, *, usage: LLMUsage) -> float:
    return _record(service, 0, 0, max(Decimal(str(cost_usd)), Decimal(0)), usage, pricing.Details())


def _record(model: str, input_tokens: int, output_tokens: int, amount: Decimal,  # noqa: PLR0913 - provider counters
            usage: LLMUsage, counts: pricing.Details) -> float:
    cost = float(amount)
    labels = {"feature": usage.feature.value, "model": model or "unknown"}
    _calls.add(1, labels)
    _tokens.add(input_tokens, {**labels, "direction": "input"})
    _tokens.add(output_tokens, {**labels, "direction": "output"})
    _cost.add(cost, labels)
    span = trace.get_current_span()
    span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
    span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
    span.set_attribute("wi.llm.cost_usd", cost)

    if not _database_url() or cost <= 0:
        return cost
    params: dict[str, Any] = {
        "day": _today(), "user_id": str(usage.user_id) if usage.user_id else None,
        "feature": usage.feature.value, "model": model or "unknown",
        "input": input_tokens, "output": output_tokens, "cost": cost,
    }
    req = credits.current()
    if req and model != "exa-search" and pricing.sku(model) not in pricing.RATES:
        logger.error("Unpriced model, billed to Wi", extra={"model": model})
        req = None
    if req:
        with req.lock:
            req.spent += amount * credits.PER_USD
            req.feature = usage.feature.value
        params.update(payer=str(req.payer), request_id=str(req.request_id), channel=req.channel,
                      activity="web_research" if model == "exa-search" else "ai",
                      version=pricing.PRICE_TABLE_VERSION, reference=str(uuid.uuid4()),
                      cached=counts.cached, writes=counts.writes, audio=counts.audio, cost=amount)
    try:
        row = _execute(_CALL_SQL if req else _RECORD_SQL, params)
        total = float(row[0]) if row else 0.0
        budget = daily_budget_usd()
        if total - cost < 0.8 * budget <= total:
            logger.warning("LLM spend passed 80% of the daily budget", extra={"spent_usd": round(total, 4), "budget_usd": budget})
    except Exception:
        if req and credits.mode_for(req.payer) != "shadow":
            req.blocked = True
        logger.error("LLM usage record failed", exc_info=True, extra={"model": model, "cost_usd": cost})
    return cost


# ------------------------------------------------------------- LangChain

try:
    from langchain_core.callbacks import AsyncCallbackHandler
except ImportError:  # llm_gateway is also used where LangChain isn't installed
    AsyncCallbackHandler = object  # type: ignore[assignment,misc]  # fallback base class when LangChain is absent


USAGE_METADATA_KEY = "wi_llm_usage"


def usage_metadata(usage: LLMUsage) -> dict[str, LLMUsage]:
    """For a LangChain run's config: config={"metadata": usage_metadata(...)}.
    Every model call inside that run is then attributed to this usage."""
    return {USAGE_METADATA_KEY: usage}


class BudgetCallback(AsyncCallbackHandler):
    """Applies the daily cap to a LangChain chat model and records each
    call's usage: pass callbacks=[BudgetCallback(usage)] when building it.

    A model built once and shared across users (the WhatsApp agent) gets
    the user per run instead: the run's config metadata carries an
    LLMUsage (usage_metadata()), which takes precedence over the one given
    here. raise_error makes LangChain propagate LLMBudgetExceeded instead
    of swallowing it."""

    raise_error = True
    run_inline = True

    def __init__(self, usage: LLMUsage):
        self._default = usage
        self._by_run: dict[uuid.UUID, LLMUsage] = {}

    def _remember(self, run_id: uuid.UUID, metadata: dict[str, Any] | None) -> None:
        usage = (metadata or {}).get(USAGE_METADATA_KEY)
        self._by_run[run_id] = usage if isinstance(usage, LLMUsage) else self._default

    async def on_chat_model_start(
        self, serialized: Any, messages: Any, *, run_id: uuid.UUID, metadata: dict[str, Any] | None = None, **kwargs: Any,
    ) -> None:
        import asyncio

        await asyncio.to_thread(ensure_within_budget)
        self._remember(run_id, metadata)

    async def on_llm_start(
        self, serialized: Any, prompts: Any, *, run_id: uuid.UUID, metadata: dict[str, Any] | None = None, **kwargs: Any,
    ) -> None:
        import asyncio

        await asyncio.to_thread(ensure_within_budget)
        self._remember(run_id, metadata)

    async def on_llm_end(self, response: Any, *, run_id: uuid.UUID, **kwargs: Any) -> None:
        import asyncio

        usage = self._by_run.pop(run_id, self._default)
        model, input_tokens, output_tokens = _langchain_usage(response)
        if input_tokens or output_tokens:
            output = getattr(response, "llm_output", None) or {}
            raw = output.get("token_usage") or output.get("usage")
            if raw:
                await asyncio.to_thread(record_provider, model, raw, usage)
            else:
                # LangChain's normalized input_tokens already include cache reads and writes.
                for generations in response.generations:
                    for generation in generations:
                        meta = getattr(generation.message, "usage_metadata", None) or {}
                        await asyncio.to_thread(record_usage, model, meta.get("input_tokens", 0),
                                                meta.get("output_tokens", 0), usage=usage, counts=pricing.details(meta))

    async def on_llm_error(self, error: BaseException, *, run_id: uuid.UUID, **kwargs: Any) -> None:
        self._by_run.pop(run_id, None)


def _langchain_usage(response: Any) -> tuple[str, int, int]:
    output = getattr(response, "llm_output", None) or {}
    model = output.get("model_name") or output.get("model") or ""
    usage = output.get("token_usage") or output.get("usage") or {}
    input_tokens = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
    output_tokens = usage.get("completion_tokens") or usage.get("output_tokens") or 0
    if not (input_tokens or output_tokens):
        for generations in getattr(response, "generations", None) or []:
            for generation in generations:
                message = getattr(generation, "message", None)
                meta = getattr(message, "usage_metadata", None) or {}
                input_tokens += meta.get("input_tokens", 0)
                output_tokens += meta.get("output_tokens", 0)
                model = model or (getattr(message, "response_metadata", None) or {}).get("model_name", "")
    return model, int(input_tokens), int(output_tokens)
