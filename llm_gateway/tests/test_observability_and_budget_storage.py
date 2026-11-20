"""Sentry start-up with a DSN (never a real Sentry: sentry_sdk.init is
replaced) and the budget's Postgres plumbing (a fake psycopg2 connection)."""
import builtins
import logging
import sys
import uuid
from types import SimpleNamespace

import pytest

from llm_gateway import budget, observability
from llm_gateway.usage import Feature, LLMUsage

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")
TEST_USAGE = LLMUsage(Feature.INTERNAL_SCRIPT, TEST_USER)

# ------------------------------------------------------------ observability


@pytest.fixture
def sentry(monkeypatch):
    import sentry_sdk

    calls = SimpleNamespace(init=None, tags={})
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: setattr(calls, "init", kwargs))
    monkeypatch.setattr(sentry_sdk, "set_tag", lambda key, value: calls.tags.__setitem__(key, value))
    monkeypatch.setattr(observability, "_initialised", False)
    monkeypatch.setenv("SENTRY_DSN", "https://public@sentry.example/1")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "abc123")
    return calls


def test_with_a_dsn_sentry_starts_once_with_privacy_settings(sentry):
    assert observability.init_error_tracking("llm-gateway") is True
    options = sentry.init
    assert options["dsn"] == "https://public@sentry.example/1"
    assert options["environment"] == "production"
    assert options["release"] == "abc123"
    assert options["server_name"] == "llm-gateway"
    assert options["send_default_pii"] is False
    assert options["max_request_body_size"] == "never"
    assert options["include_local_variables"] is False
    assert options["before_send"] is observability._scrub
    assert sentry.tags == {"service": "llm-gateway"}

    sentry.init = None
    assert observability.init_error_tracking("llm-gateway") is False  # already on
    assert sentry.init is None


def test_a_blank_dsn_is_off(sentry, monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "   ")
    assert observability.init_error_tracking("x") is False
    assert sentry.init is None


def test_without_sentry_sdk_installed_tracking_stays_off(sentry, monkeypatch, caplog):
    real_import = builtins.__import__

    def no_sentry(name, *args, **kwargs):
        if name.startswith("sentry_sdk"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_sentry)
    with caplog.at_level(logging.WARNING, logger="llm_gateway.observability"):
        assert observability.init_error_tracking("x") is False
    assert "sentry-sdk is not installed" in caplog.text
    assert observability._initialised is False


def test_scrub_tolerates_events_without_request_or_exception():
    assert observability._scrub({"message": "hi"}, None) == {"message": "hi"}
    assert observability._scrub({"request": "not a dict", "exception": {"values": None}}, None)["request"] == "not a dict"


def test_wi_common_re_exports_the_same_function():
    from wi_common import observability as common_observability

    assert common_observability.init_error_tracking is observability.init_error_tracking


# ---------------------------------------------------------- budget storage

class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.description = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        if self.conn.fail:
            raise ConnectionError("server closed the connection")
        self.conn.executed.append((sql, params))
        self.description = [("cost_usd",)] if "RETURNING" in sql or sql.startswith("SELECT") else None

    def fetchone(self):
        return self.conn.row


class FakeConnection:
    def __init__(self, fail=False, row=(1.25,)):
        self.fail, self.row = fail, row
        self.closed = 0
        self.autocommit = False
        self.executed = []

    def cursor(self):
        return FakeCursor(self)


@pytest.fixture
def fake_psycopg2(monkeypatch):
    connections = []
    plan = []  # per-connect: fail?

    def connect(url, connect_timeout):
        conn = FakeConnection(fail=plan.pop(0) if plan else False)
        conn.url, conn.connect_timeout = url, connect_timeout
        connections.append(conn)
        return conn

    monkeypatch.setitem(sys.modules, "psycopg2", SimpleNamespace(connect=connect))
    monkeypatch.setattr(budget, "_conn", None)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://postgres@localhost/test_db")
    return SimpleNamespace(connections=connections, plan=plan)


def test_the_connection_uses_a_plain_postgres_url_and_autocommit(fake_psycopg2):
    assert budget.spent_today() == 1.25
    conn = fake_psycopg2.connections[0]
    assert conn.url == "postgresql://postgres@localhost/test_db"
    assert conn.autocommit is True and conn.connect_timeout == 5
    sql, params = conn.executed[0]
    assert sql.startswith("SELECT cost_usd FROM llm_daily_spend") and params == (budget._today(),)


def test_the_connection_is_reused(fake_psycopg2):
    budget.spent_today()
    budget.spent_today()
    assert len(fake_psycopg2.connections) == 1


def test_a_dropped_connection_is_reopened_once(fake_psycopg2):
    fake_psycopg2.plan.extend([True, False])
    assert budget.spent_today() == 1.25
    assert len(fake_psycopg2.connections) == 2


def test_a_second_failure_is_raised(fake_psycopg2):
    fake_psycopg2.plan.extend([True, True])
    with pytest.raises(ConnectionError):
        budget.spent_today()
    assert budget._conn is None


def test_no_row_today_means_nothing_spent(fake_psycopg2):
    budget.spent_today()
    fake_psycopg2.connections[0].row = None
    assert budget.spent_today() == 0.0


def test_a_statement_without_a_result_returns_none(fake_psycopg2):
    assert budget._execute("UPDATE llm_daily_spend SET calls = calls", ()) is None


@pytest.mark.parametrize("raw,expected", [("12.5", 12.5), ("not a number", budget.DEFAULT_DAILY_BUDGET_USD)])
def test_daily_budget_parsing(monkeypatch, raw, expected):
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", raw)
    assert budget.daily_budget_usd() == expected


def test_without_a_database_nothing_is_checked_or_stored(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(budget, "_execute", lambda *a: pytest.fail("must not touch the database"))
    budget.ensure_within_budget()
    assert budget.record_usage("gpt-4o", 1_000_000, 0, usage=TEST_USAGE) == pytest.approx(2.50)


def test_a_free_call_is_not_stored(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/test")
    monkeypatch.setattr(budget, "_execute", lambda *a: pytest.fail("must not touch the database"))
    assert budget.record_usage("gpt-4o", 0, 0, usage=TEST_USAGE) == 0.0


def test_crossing_eighty_percent_logs_a_warning_once(monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/test")
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "10")
    totals = iter([(7.9,), (8.4,), (8.9,)])
    monkeypatch.setattr(budget, "_execute", lambda sql, params: next(totals))
    with caplog.at_level(logging.WARNING, logger="llm_gateway.budget"):
        for _ in range(3):
            budget.record_usage("gpt-4o", 200_000, 0, usage=TEST_USAGE)  # $0.50 each
    assert caplog.text.count("passed 80% of the daily budget") == 1


def test_a_failed_usage_write_is_logged_not_raised(monkeypatch, caplog):
    monkeypatch.setenv("DATABASE_URL", "postgresql://x/test")

    def down(sql, params):
        raise ConnectionError("db down")

    monkeypatch.setattr(budget, "_execute", down)
    with caplog.at_level(logging.ERROR, logger="llm_gateway.budget"):
        assert budget.record_usage("gpt-4o", 1000, 0, usage=TEST_USAGE) > 0
    assert "LLM usage record failed" in caplog.text


# ------------------------------------------------------- LangChain usage

def test_langchain_usage_from_llm_output():
    response = SimpleNamespace(llm_output={"model_name": "gpt-4o", "token_usage": {"prompt_tokens": 10, "completion_tokens": 4}})
    assert budget._langchain_usage(response) == ("gpt-4o", 10, 4)


def test_langchain_usage_from_message_metadata_when_llm_output_is_empty():
    message = SimpleNamespace(
        usage_metadata={"input_tokens": 7, "output_tokens": 2},
        response_metadata={"model_name": "claude-haiku-4-5"},
    )
    response = SimpleNamespace(llm_output=None, generations=[[SimpleNamespace(message=message)], [SimpleNamespace(message=None)]])
    assert budget._langchain_usage(response) == ("claude-haiku-4-5", 7, 2)


def test_langchain_usage_without_any_usage_is_zero():
    assert budget._langchain_usage(SimpleNamespace()) == ("", 0, 0)


@pytest.mark.asyncio
async def test_budget_callback_checks_on_llm_start_and_skips_empty_usage(monkeypatch):
    pytest.importorskip("langchain_core")
    checks, records = [], []
    monkeypatch.setattr(budget, "ensure_within_budget", lambda: checks.append(1))
    monkeypatch.setattr(budget, "record_usage", lambda *a: records.append(a))
    callback = budget.BudgetCallback(LLMUsage(Feature.INTERNAL_SCRIPT))
    run_id = uuid.uuid4()
    await callback.on_llm_start({}, ["prompt"], run_id=run_id)
    await callback.on_llm_end(SimpleNamespace(llm_output={}, generations=[]), run_id=run_id)
    assert checks == [1] and records == []
