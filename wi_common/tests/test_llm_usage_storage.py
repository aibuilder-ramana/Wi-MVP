"""llm_usage against a real Postgres: the per-user rows and the daily total
are written together, calls with no user aggregate into one row (NULLS NOT
DISTINCT), and a user's rows go with their account."""
import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from llm_gateway import budget
from llm_gateway.usage import Feature, LLMUsage

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest.fixture
def database(monkeypatch):
    from wi_common.db.models import Base, LLMDailySpend, LLMUsageDaily, User
    from wi_common.utils.testing import assert_disposable_database

    assert TEST_URL
    assert_disposable_database(TEST_URL)
    engine = create_engine(TEST_URL.replace("+asyncpg", "+psycopg2"), poolclass=NullPool)
    tables = [User.__table__, LLMDailySpend.__table__, LLMUsageDaily.__table__]
    with engine.begin() as conn:
        Base.metadata.create_all(conn, tables=tables)
        conn.execute(text("TRUNCATE users, llm_usage, llm_daily_spend RESTART IDENTITY CASCADE"))
    monkeypatch.setenv("DATABASE_URL", TEST_URL)
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "1000")
    monkeypatch.setattr(budget, "_conn", None)
    yield engine
    if budget._conn is not None:
        budget._conn.close()
    budget._conn = None
    engine.dispose()


def _add_user(engine) -> uuid.UUID:
    from sqlalchemy.orm import Session

    from wi_common.db.models import User

    user_id = uuid.uuid4()
    with Session(engine) as session, session.begin():
        session.add(User(id=user_id, phone_number=None, preferences={}, invite_code=uuid.uuid4().hex[:8]))
    return user_id


def _rows(engine) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(
            "SELECT user_id, feature, model, calls, input_tokens, output_tokens, cost_usd::float "
            "FROM llm_usage ORDER BY feature, user_id NULLS FIRST"
        ))]


def test_usage_is_recorded_per_user_and_feature_alongside_the_daily_total(database):
    alice, bob = _add_user(database), _add_user(database)
    budget.record_usage("gpt-4o-mini", 1_000_000, 0, usage=LLMUsage(Feature.RAG_ANSWER, alice))
    budget.record_usage("gpt-4o-mini", 1_000_000, 1_000_000, usage=LLMUsage(Feature.RAG_ANSWER, alice))
    budget.record_usage("gpt-4o-mini", 1_000_000, 0, usage=LLMUsage(Feature.GMAIL_FILTER, bob))

    assert _rows(database) == [
        (bob, "gmail.filter", "gpt-4o-mini", 1, 1_000_000, 0, pytest.approx(0.15)),
        (alice, "rag.answer", "gpt-4o-mini", 2, 2_000_000, 1_000_000, pytest.approx(0.90)),
    ]
    assert budget.spent_today() == pytest.approx(1.05)  # the total matches the rows


def test_calls_with_no_user_add_up_in_one_row(database):
    for _ in range(3):
        budget.record_usage("gpt-4o-mini", 1_000_000, 0, usage=LLMUsage(Feature.INTERNAL_SCRIPT))
    assert _rows(database) == [(None, "internal.script", "gpt-4o-mini", 3, 3_000_000, 0, pytest.approx(0.45))]


def test_a_deleted_account_takes_its_usage_rows_with_it(database):
    alice = _add_user(database)
    budget.record_usage("gpt-4o-mini", 1_000_000, 0, usage=LLMUsage(Feature.AGENT_REPLY, alice))
    with database.begin() as conn:
        conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": alice})
    assert _rows(database) == []
    assert budget.spent_today() == pytest.approx(0.15)  # the anonymous daily total is kept
