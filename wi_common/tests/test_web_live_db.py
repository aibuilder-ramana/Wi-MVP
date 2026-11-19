"""Shared fixtures for the wi_web_service API tests that run the real FastAPI
app against a disposable Postgres (NUDGES_TEST_DATABASE_URL, the throwaway
database CI's nudges tests use; skipped without it).

`live_db` points the one shared db_manager at that database, so the real
session-cookie lookup, the real queries and the real commits all run. Other
test_web_* modules import the fixtures from here.
"""
import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.db.session import db_manager
from wi_web_service import main
from wi_web_service.auth import rate_limit, session
from wi_web_service.config import get_settings

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
requires_db = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


_schema_ready: list[bool] = []   # create_all once per test run


def run(coro):
    """Runs one coroutine to completion on its own loop (the TestClient runs
    the app on another one; NullPool keeps connections from crossing loops)."""
    return asyncio.run(coro)


class LiveDb:
    def __init__(self, factory):
        self.factory = factory

    def add(self, *rows):
        async def _add():
            async with self.factory() as s:
                s.add_all(rows)
                await s.commit()
        run(_add())
        return rows[0] if len(rows) == 1 else rows

    def get(self, model, key):
        async def _get():
            async with self.factory() as s:
                return await s.get(model, key)
        return run(_get())

    def scalars(self, statement):
        async def _q():
            async with self.factory() as s:
                return list((await s.execute(statement)).scalars().all())
        return run(_q())

    def sql(self, statement, **params):
        async def _q():
            async with self.factory() as s:
                result = await s.execute(text(statement), params)
                await s.commit()
                return result
        return run(_q())

    def user(self, **fields):
        from wi_common.db.models import User

        fields.setdefault("id", uuid.uuid4())
        fields.setdefault("invite_code", uuid.uuid4().hex[:12].upper())
        return self.add(User(**fields))


@pytest.fixture
def live_db(monkeypatch):
    if not TEST_URL:
        pytest.skip("set NUDGES_TEST_DATABASE_URL to a disposable Postgres")
    from wi_common.db.models import Base
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # these tests TRUNCATE - never a real database
    engine = create_async_engine(TEST_URL, poolclass=NullPool)

    async def _reset():
        async with engine.begin() as conn:
            if not _schema_ready:
                await conn.run_sync(Base.metadata.create_all)
            names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
            await conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    run(_reset())
    _schema_ready.append(True)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(db_manager, "_engine", engine)
    monkeypatch.setattr(db_manager, "_session_factory", factory)
    yield LiveDb(factory)
    run(engine.dispose())


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    rate_limit._counters.clear()
    yield
    rate_limit._counters.clear()


@pytest.fixture
def client():
    # https so the Secure session cookie is sent back; no lifespan (no schema check).
    return TestClient(main.app, base_url="https://testserver")


def session_cookie(user_id) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(days=1)},
        get_settings().session.secret_key, algorithm=session.JWT_ALGORITHM,
    )


def sign_in(client, user_id) -> TestClient:
    client.cookies.set(session.SESSION_COOKIE, session_cookie(user_id))
    return client


@requires_db
def test_the_live_db_fixture_reaches_the_real_session_lookup(live_db, client):
    user = live_db.user(name="Asha", phone_number="+918000000001")
    assert client.get("/api/me/invite").status_code == 401
    response = sign_in(client, user.id).get("/api/me/invite")
    assert response.status_code == 200 and response.json() == {"invite_code": user.invite_code, "invited_count": 0}
