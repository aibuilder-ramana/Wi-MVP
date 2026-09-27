"""LLM-based (not regex) extraction of a financial transaction from an
email, if it describes one.

A regex-only approach was built and fully tested here first (100%
accurate against every known synthetic bank-alert template), then
explicitly rejected: a regex only recognizes the exact templates it was
written for - a new bank, a differently-worded alert, or a non-Indian
currency silently produces nothing, with no visibility that anything was
missed. A narrow LLM call generalizes to phrasing it has never seen,
while still being reliable because its output is constrained to one small
JSON object it either fills in from what the email actually says or
declines (is_transaction: false) - never asked to model a whole graph of
entities/relationships the way Graphiti's own extraction is, so it isn't
competing with a dozen other decisions the way that extraction is.

Runs on every email, no keyword pre-filter - an earlier version skipped
the call for emails that didn't match a hardcoded list of money-related
words, but that's exactly the kind of fixed-pattern guess this module
exists to avoid (a real transaction worded without any word on that
list would silently never even get a chance). Kept cost-aware a
different way: the default (not the heavier extraction_model) model,
small max_tokens - same shape as the other narrow, single-purpose LLM
calls already in this codebase (see wi_super_root/query/helpers.py's
classify_message/extract_topic_keywords, and this package's own
gmail.py _clean_content).
"""
import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from llm_gateway.clients import build_client

from wi_data_access.config import get_settings

logger = logging.getLogger("wi_ingestion")

_SYSTEM_PROMPT = (
    "You extract a single financial transaction from an email, if the email "
    "describes one (a payment, charge, debit, credit, refund, or bank/UPI "
    "transfer with a specific amount). Most emails are NOT transactions - "
    'if this one is not, respond with exactly {"is_transaction": false}.\n\n'
    "If it IS a transaction, respond with a single JSON object with these "
    "exact fields:\n"
    '{"is_transaction": true, "amount": <number>, "currency": "<ISO 4217 '
    'code, e.g. INR, USD, EUR - infer from an explicit symbol/wording '
    "(Rs./₹ = INR, $ = USD, € = EUR, etc.) if the email doesn't spell out "
    'the code itself. Only if genuinely no currency signal exists '
    'anywhere in the text, use null - never default to any one currency '
    'as a guess>", "merchant": "<who was paid or who paid, as named in the '
    'email>", "transaction_type": "<one of: debit, credit, upi, refund>", '
    '"bank": "<bank or card issuer name if mentioned, else null>", '
    '"occurred_at": "<ISO 8601 timestamp if a specific date (and time, if '
    'given) is stated, else null>"}\n\n'
    "Only extract values the email actually states - never guess or "
    "estimate a missing amount or date; if the date is missing/unclear, "
    'set "occurred_at" to null rather than inventing one. Respond with '
    "only the JSON object, no commentary, no markdown fences."
)

_VALID_TRANSACTION_TYPES = {"debit", "credit", "upi", "refund"}


@dataclass
class ExtractedTransaction:
    amount: Decimal
    currency: str
    merchant: str
    transaction_type: str
    bank: Optional[str]
    occurred_at: datetime


async def extract_transaction(subject: str, body: str, sender: str) -> Optional[ExtractedTransaction]:
    """Best-effort - returns None if this isn't a transaction email, the
    email doesn't state a clear date, or on any parsing/LLM failure.
    Never raises.
    """
    subject = subject or ""
    body = body or ""

    try:
        cfg = get_settings().llm
        # The default model, not extraction_model - this is a narrow,
        # single-purpose classification-shaped call, not the kind of
        # broad graph extraction extraction_model exists for.
        client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
        prompt = f"Subject: {subject}\nFrom: {sender or ''}\n\n{body}"
        result = await asyncio.to_thread(
            client.complete, _SYSTEM_PROMPT, prompt, 200, {"type": "json_object"}, 0.0,
        )
        data = json.loads(result.strip())
        if not data.get("is_transaction"):
            return None

        occurred_at_raw = data.get("occurred_at")
        if not occurred_at_raw:
            # No stated date - not enough to trust as a real ledger row
            # (a transaction we can't place in time can't answer a
            # date-filtered question correctly either way).
            return None
        occurred_at = datetime.fromisoformat(occurred_at_raw)
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=timezone.utc)

        currency = data.get("currency")
        if not currency:
            # No currency signal at all - guessing one (the old behavior
            # defaulted to INR) would silently mislabel a real amount in
            # a different currency, corrupting any total that mixes it
            # with genuinely-INR transactions. Same "don't guess, skip
            # instead" rule as the missing-date case above.
            return None

        transaction_type = str(data.get("transaction_type") or "debit").lower()
        if transaction_type not in _VALID_TRANSACTION_TYPES:
            # An unrecognized value here (a synonym the model used, or
            # adversarial content) would silently corrupt the
            # `transaction_type != "refund"` exclusion filter every
            # spend-total query relies on (found via security audit,
            # 2026-09) - default to the most common real case rather
            # than trust an unvalidated string into that filter.
            transaction_type = "debit"

        return ExtractedTransaction(
            amount=Decimal(str(data["amount"])),
            currency=str(currency).upper()[:10],
            merchant=str(data["merchant"]).strip()[:255],
            transaction_type=transaction_type,
            bank=(str(data["bank"]).strip()[:100] if data.get("bank") else None),
            occurred_at=occurred_at,
        )
    except (json.JSONDecodeError, KeyError, InvalidOperation, ValueError, TypeError):
        logger.warning("extract_transaction: unparseable or incomplete LLM output")
        return None
    except Exception:
        logger.exception("extract_transaction failed")
        return None
