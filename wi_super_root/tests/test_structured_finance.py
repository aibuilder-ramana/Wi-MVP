"""Covers wi_super_root/query/structured/finance.py's metric-dispatch
logic against a fake Postgres session - real SQLAlchemy filter-building
(_base_query) runs for real, only the actual DB round-trip is faked, so
this catches a mistake in the WHERE/join logic itself, not just the
branching.
"""
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from wi_super_root.query.structured import finance as finance_module


class _FakeScalars:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return _FakeScalars(self._rows)


class _FakeSession:
    def __init__(self, rows_by_call):
        self._rows_by_call = list(rows_by_call)

    async def execute(self, stmt):
        return _FakeResult(self._rows_by_call.pop(0) if self._rows_by_call else [])


def _row(amount, merchant="ZOMATO", bank="HDFC Bank", transaction_type="debit"):
    return SimpleNamespace(amount=Decimal(str(amount)), merchant=merchant, bank=bank,
                            transaction_type=transaction_type,
                            occurred_at=datetime(2026, 9, 1, tzinfo=timezone.utc))


def _patch_session(monkeypatch, *row_batches, known_banks=()):
    fake_session = _FakeSession(row_batches)

    class _Ctx:
        async def __aenter__(self):
            return fake_session

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(finance_module.db_manager, "session", lambda: _Ctx())

    async def fake_known_banks(user_id):
        return list(known_banks)

    monkeypatch.setattr(finance_module, "_known_banks", fake_known_banks)


async def test_sum_metric_totals_matching_rows(monkeypatch):
    _patch_session(monkeypatch, [_row(100), _row(50.5)])

    result = await finance_module.compute_finance_result(
        None, {"finance_metric": None, "merchant": "ZOMATO"}, None, None,
    )

    assert result == {"metric": "sum", "merchant": "ZOMATO", "bank": None, "total": 150.5, "count": 2}


async def test_sum_for_a_single_named_bank_actually_filters_by_it(monkeypatch):
    """Regression test for a real bug found via the full golden-suite run:
    "How much did I spend on HDFC Bank last week?" summed EVERY bank's
    transactions (15122.03 instead of the correct 4747.83) because only
    compare_banks ever read the "banks" field - a single named bank was
    silently ignored by every other metric."""
    _patch_session(monkeypatch, [_row(200, bank="HDFC Bank")])

    result = await finance_module.compute_finance_result(
        None, {"finance_metric": None, "banks": ["HDFC Bank"]}, None, None,
    )

    assert result == {"metric": "sum", "merchant": None, "bank": "HDFC Bank", "total": 200.0, "count": 1}


async def test_a_bank_name_misclassified_as_merchant_gets_corrected(monkeypatch):
    """Regression test: the classifier isn't perfectly deterministic even
    at temperature=0 - across 3 identical calls for the same question it
    put "HDFC Bank" in `merchant` twice out of three tries. Since we know
    the real bank names on file independently, a `merchant` value that's
    actually a known bank must still filter by bank, not merchant."""
    _patch_session(monkeypatch, [_row(200, bank="HDFC Bank")], known_banks=["HDFC Bank", "ICICI Bank"])

    result = await finance_module.compute_finance_result(
        None, {"finance_metric": None, "merchant": "HDFC Bank", "banks": None}, None, None,
    )

    assert result == {"metric": "sum", "merchant": None, "bank": "HDFC Bank", "total": 200.0, "count": 1}


async def test_top_merchant_picks_the_highest_total_not_the_most_transactions(monkeypatch):
    # AMAZON: one big transaction (500). ZOMATO: three small ones (3*100=300).
    # A count-based (not sum-based) bug would wrongly pick ZOMATO here.
    _patch_session(monkeypatch, [
        _row(500, merchant="AMAZON"),
        _row(100, merchant="ZOMATO"), _row(100, merchant="ZOMATO"), _row(100, merchant="ZOMATO"),
    ])

    result = await finance_module.compute_finance_result(
        None, {"finance_metric": "top_merchant"}, None, None,
    )

    assert result == {"metric": "top_merchant", "merchant": "AMAZON", "total": 500.0}


async def test_existence_true_includes_transaction_details_not_just_a_boolean(monkeypatch):
    """Regression test: a real golden-suite failure marked "Have I made
    any payments to AMAZON?" -> "Yes, ..." as failing because the pass
    criteria also wanted transaction details, which the old existence
    result never gave the phrasing step a chance to include."""
    _patch_session(monkeypatch, [_row(100, merchant="NETFLIX")])

    result = await finance_module.compute_finance_result(
        None, {"finance_metric": "existence", "merchant": "NETFLIX"}, None, None,
    )

    assert result == {
        "metric": "existence", "merchant": "NETFLIX", "bank": None,
        "exists": True, "count": 1, "total": 100.0,
    }


async def test_existence_false_when_nothing_matches(monkeypatch):
    _patch_session(monkeypatch, [])

    result = await finance_module.compute_finance_result(
        None, {"finance_metric": "existence", "merchant": "NETFLIX"}, None, None,
    )

    assert result == {"metric": "existence", "merchant": "NETFLIX", "bank": None, "exists": False}


async def test_compare_banks_totals_each_bank_independently(monkeypatch):
    _patch_session(monkeypatch, [_row(200, bank="HDFC Bank")], [_row(100, bank="ICICI Bank")])

    result = await finance_module.compute_finance_result(
        None, {"finance_metric": "compare_banks", "banks": ["HDFC Bank", "ICICI Bank"]}, None, None,
    )

    assert result == {"metric": "compare_banks", "results": [
        {"bank": "HDFC Bank", "total": 200.0, "count": 1},
        {"bank": "ICICI Bank", "total": 100.0, "count": 1},
    ]}


def test_base_query_excludes_refunds():
    stmt = finance_module._base_query(None, None, None, None, None)
    compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "refund" in compiled
    assert "!=" in compiled


def test_base_query_filters_by_bank_when_given():
    stmt = finance_module._base_query(None, None, "HDFC Bank", None, None)
    compiled = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "bank" in compiled.lower()
    assert "HDFC Bank" in compiled
