"""Daily spend cap for every LLM and embedding call Wi makes.

One counter per UTC day in Postgres (llm_daily_spend), shared by every
service and replica. Before each call, ensure_within_budget() refuses it
once today's spend has reached LLM_DAILY_BUDGET_USD (default $5). After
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
from datetime import UTC, date, datetime, timezone
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from psycopg2.extensions import connection as PgConnection

logger = logging.getLogger("llm_gateway.budget")

DEFAULT_DAILY_BUDGET_USD = 5.0

# USD per 1M tokens: (input, output). Matched by longest prefix, so dated
# variants ("gpt-4o-2024-08-06") use their family's price.
PRICES_PER_MILLION = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-5-nano": (0.05, 0.40),
    "gpt-5-mini": (0.25, 2.00),
    "gpt-5": (1.25, 10.00),
    "o4-mini": (1.10, 4.40),
    "o3": (2.00, 8.00),
    "text-embedding-3-small": (0.02, 0.0),
    "text-embedding-3-large": (0.13, 0.0),
    "claude-haiku": (1.00, 5.00),
    "claude-sonnet": (3.00, 15.00),
    "claude-opus": (15.00, 75.00),
}
# Anything not listed is charged at a deliberately high rate, so an
# unknown model can only make the cap stricter, never looser.
UNKNOWN_MODEL_PRICE = (5.00, 15.00)


class LLMBudgetExceeded(RuntimeError):
    """Today's LLM spend has reached LLM_DAILY_BUDGET_USD."""


def daily_budget_usd() -> float:
    try:
        return float(os.environ.get("LLM_DAILY_BUDGET_USD", DEFAULT_DAILY_BUDGET_USD))
    except ValueError:
        return DEFAULT_DAILY_BUDGET_USD


def price_for(model: str) -> tuple[float, float]:
    name = (model or "").lower()
    for prefix in sorted(PRICES_PER_MILLION, key=len, reverse=True):
        if name.startswith(prefix):
            return PRICES_PER_MILLION[prefix]
    return UNKNOWN_MODEL_PRICE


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


def _execute(sql: str, params: tuple[object, ...]) -> tuple[Any, ...] | None:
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


def ensure_within_budget() -> None:
    """Raises LLMBudgetExceeded once today's spend has reached the cap."""
    if not _database_url():
        return
    budget = daily_budget_usd()
    try:
        spent = spent_today()
    except Exception:
        logger.error("LLM budget check failed; allowing the call", exc_info=True)
        return
    if spent >= budget:
        logger.error("LLM daily budget reached; refusing call", extra={"spent_usd": round(spent, 4), "budget_usd": budget})
        raise LLMBudgetExceeded(f"Daily LLM budget of ${budget:.2f} reached (spent ${spent:.2f} today)")


def record_usage(model: str, input_tokens: int, output_tokens: int = 0) -> float:
    """Adds one call's cost to today's total. Returns the cost added."""
    cost = estimate_cost(model, input_tokens or 0, output_tokens or 0)
    if not _database_url() or cost <= 0:
        return cost
    try:
        row = _execute(
            "INSERT INTO llm_daily_spend (day, cost_usd, calls, updated_at) VALUES (%s, %s, 1, now()) "
            "ON CONFLICT (day) DO UPDATE SET cost_usd = llm_daily_spend.cost_usd + EXCLUDED.cost_usd, "
            "calls = llm_daily_spend.calls + 1, updated_at = now() RETURNING cost_usd",
            (_today(), cost),
        )
        total = float(row[0]) if row else 0.0
        budget = daily_budget_usd()
        if total - cost < 0.8 * budget <= total:
            logger.warning("LLM spend passed 80% of the daily budget", extra={"spent_usd": round(total, 4), "budget_usd": budget})
    except Exception:
        logger.error("LLM usage record failed", exc_info=True, extra={"model": model, "cost_usd": cost})
    return cost


# ------------------------------------------------------------- LangChain

try:
    from langchain_core.callbacks import AsyncCallbackHandler
except ImportError:  # llm_gateway is also used where LangChain isn't installed
    AsyncCallbackHandler = object  # type: ignore[assignment,misc]  # fallback base class when LangChain is absent


class BudgetCallback(AsyncCallbackHandler):
    """Applies the daily cap to a LangChain chat model: pass
    callbacks=[BudgetCallback()] when building it. raise_error makes
    LangChain propagate LLMBudgetExceeded instead of swallowing it."""

    raise_error = True
    run_inline = True

    async def on_chat_model_start(self, serialized: Any, messages: Any, **kwargs: Any) -> None:
        import asyncio

        await asyncio.to_thread(ensure_within_budget)

    async def on_llm_start(self, serialized: Any, prompts: Any, **kwargs: Any) -> None:
        import asyncio

        await asyncio.to_thread(ensure_within_budget)

    async def on_llm_end(self, response: Any, **kwargs: Any) -> None:
        import asyncio

        model, input_tokens, output_tokens = _langchain_usage(response)
        if input_tokens or output_tokens:
            await asyncio.to_thread(record_usage, model, input_tokens, output_tokens)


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
