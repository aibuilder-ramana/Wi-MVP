"""Covers wi_ingestion/finance/parser.py's extract_transaction: the LLM
call is mocked (no real network/cost), testing the Python-side handling
of its output - the "never guess a missing date or currency" rule this
session added after finding the old defaults (skip silently on missing
date; default to INR on missing currency) each caused a real, wrong
answer downstream rather than a visibly-missing one.
"""
import json
from decimal import Decimal
from types import SimpleNamespace

from wi_ingestion.finance import parser as parser_module


def _settings():
    return SimpleNamespace(llm=SimpleNamespace(provider="offline", model="m", api_key="", base_url=""))


async def _fake_to_thread(fn, *args):
    return fn(*args)


def _mock_llm(monkeypatch, response: str):
    monkeypatch.setattr(parser_module, "get_settings", lambda: _settings())
    fake_client = SimpleNamespace(complete=lambda *a, **k: response)
    monkeypatch.setattr(parser_module, "build_client", lambda *a, **k: fake_client)
    monkeypatch.setattr(parser_module.asyncio, "to_thread", _fake_to_thread)


async def test_real_transaction_is_extracted_correctly(monkeypatch):
    _mock_llm(monkeypatch, json.dumps({
        "is_transaction": True, "amount": 842.50, "currency": "INR",
        "merchant": "ZOMATO", "transaction_type": "debit", "bank": "HDFC Bank",
        "occurred_at": "2026-09-21T06:16:10",
    }))

    result = await parser_module.extract_transaction("subject", "body", "sender@example.com")

    assert result is not None
    assert result.amount == Decimal("842.5")
    assert result.currency == "INR"
    assert result.merchant == "ZOMATO"
    assert result.bank == "HDFC Bank"


async def test_non_transaction_returns_none(monkeypatch):
    _mock_llm(monkeypatch, json.dumps({"is_transaction": False}))

    result = await parser_module.extract_transaction("Hello", "Just checking in", "friend@example.com")

    assert result is None


async def test_missing_date_returns_none_rather_than_guessing(monkeypatch):
    _mock_llm(monkeypatch, json.dumps({
        "is_transaction": True, "amount": 100, "currency": "INR",
        "merchant": "SOMEWHERE", "transaction_type": "debit", "bank": None,
        "occurred_at": None,
    }))

    result = await parser_module.extract_transaction("subject", "body", "sender@example.com")

    assert result is None


async def test_missing_currency_returns_none_rather_than_defaulting_to_inr(monkeypatch):
    """Regression test for the bug this session found and fixed: an
    earlier version defaulted to "INR" here, which would have silently
    mislabeled a real non-Indian transaction."""
    _mock_llm(monkeypatch, json.dumps({
        "is_transaction": True, "amount": 58.20, "currency": None,
        "merchant": "NETFLIX.COM", "transaction_type": "debit", "bank": None,
        "occurred_at": "2026-10-03T00:00:00",
    }))

    result = await parser_module.extract_transaction("subject", "body", "sender@example.com")

    assert result is None


async def test_unrecognized_transaction_type_defaults_to_debit_not_passed_through(monkeypatch):
    """Regression test for a security-audit finding: an unvalidated
    transaction_type could silently bypass the transaction_type !=
    "refund" exclusion filter every spend-total query relies on."""
    _mock_llm(monkeypatch, json.dumps({
        "is_transaction": True, "amount": 100, "currency": "INR",
        "merchant": "SOMEWHERE", "transaction_type": "reversal", "bank": None,
        "occurred_at": "2026-09-21T06:16:10",
    }))

    result = await parser_module.extract_transaction("subject", "body", "sender@example.com")

    assert result is not None
    assert result.transaction_type == "debit"


async def test_unparseable_llm_output_returns_none_not_raise(monkeypatch):
    _mock_llm(monkeypatch, "not valid json at all")

    result = await parser_module.extract_transaction("subject", "body", "sender@example.com")

    assert result is None
