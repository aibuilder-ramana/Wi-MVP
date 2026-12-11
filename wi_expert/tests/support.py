"""Fixtures shared by the wi-expert tests that run the real app against a
disposable Postgres (NUDGES_TEST_DATABASE_URL; skipped without it).

They are the equivalents of wi_common/tests/test_web_live_db.py for wi-expert:
`live_db` points the one shared db_manager at that database, and `client`
calls wi_expert.main.app the way the gate does, with the service token. A
signed-in call is `sign_in(client, user_id)`: the gate resolves the session
and forwards the user id in X-Wi-User-Id, so here that header is the "cookie".
Nothing here imports wi_web_service.
"""
import asyncio
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.config import get_settings as common_settings
from wi_common.db.session import db_manager
from wi_common.security.gate import USER_ID_HEADER
from wi_common.security.service_auth import SERVICE_TOKEN_HEADER
from wi_expert import main

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
requires_db = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")

# The same value the moved chat tests set in their own flag fixture (chats_on).
SERVICE_TOKEN = "test-service-token"  # noqa: S105 - a test value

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


@pytest.fixture
def service_token(monkeypatch):
    monkeypatch.setattr(common_settings().security, "internal_service_token", SERVICE_TOKEN)
    return SERVICE_TOKEN


SIGNED_IN_COOKIE = "wi_test_signed_in_user"


class GateClient(TestClient):
    """A TestClient that calls wi-expert the way the gate does: the service
    token on every request and, while the "signed-in" cookie is in the jar,
    the user id in X-Wi-User-Id. The cookie is only the test's own switch, so
    a moved test that signs out with `client.cookies.clear()` still does."""

    def request(self, method, url, **kwargs):  # type: ignore[no-untyped-def,override]
        user_id = self.cookies.get(SIGNED_IN_COOKIE)
        if user_id:
            kwargs["headers"] = {USER_ID_HEADER: user_id, **(kwargs.get("headers") or {})}
        return super().request(method, url, **kwargs)


@pytest.fixture
def client(service_token):
    """wi-expert as the gate calls it. https so a Secure cookie (none today)
    would travel; no lifespan (no schema check)."""
    test_client = GateClient(main.app, base_url="https://testserver")
    test_client.headers[SERVICE_TOKEN_HEADER] = SERVICE_TOKEN
    return test_client


def sign_in(client, user_id) -> TestClient:
    """The user the gate says is calling (X-Wi-User-Id; see wi_expert/auth.py)."""
    client.cookies.set(SIGNED_IN_COOKIE, str(user_id))
    return client


def session_cookie(user_id) -> str:
    """For the moved tests that mint a session: here it is just the user id."""
    return str(user_id)
