"""Fixtures of the wi-expert tests. They run against the disposable Postgres
of NUDGES_TEST_DATABASE_URL (skipped without it) and never import the web."""
import asyncio
import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.config import get_settings as common_settings
from wi_common.db.models import Base, User
from wi_common.db.session import db_manager
from wi_common.utils.testing import assert_disposable_database

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
requires_db = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")

SERVICE_TOKEN = "expert-test-service-token"  # noqa: S105 - a test value


def run(coro):
    """One coroutine on its own loop (NullPool keeps connections from crossing loops)."""
    return asyncio.run(coro)


@pytest.fixture(scope="session", autouse=True)
def _vector_extension():
    """The twin tables use pgvector; a fresh CI database has the files but not the extension."""
    if not TEST_URL:
        return

    async def ensure() -> None:
        engine = create_async_engine(TEST_URL, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await engine.dispose()

    run(ensure())


@pytest.fixture
def service_token(monkeypatch):
    monkeypatch.setattr(common_settings().security, "internal_service_token", SERVICE_TOKEN)
    return SERVICE_TOKEN


class LiveDb:
    def __init__(self, factory) -> None:
        self.factory = factory
        self.user_ids: list[uuid.UUID] = []

    def user(self, **fields) -> User:
        fields.setdefault("id", uuid.uuid4())
        fields.setdefault("invite_code", uuid.uuid4().hex[:12].upper())
        user = User(**fields)

        async def _add():
            async with self.factory() as session:
                session.add(user)
                await session.commit()

        run(_add())
        self.user_ids.append(user.id)
        return user


@pytest.fixture
def live_db(monkeypatch):
    """The shared db_manager on the disposable database; the users a test
    adds are removed after it (no table is truncated)."""
    if not TEST_URL:
        pytest.skip("set NUDGES_TEST_DATABASE_URL to a disposable Postgres")
    assert_disposable_database(TEST_URL)
    engine = create_async_engine(TEST_URL, poolclass=NullPool)

    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    run(_create())
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(db_manager, "_engine", engine)
    monkeypatch.setattr(db_manager, "_session_factory", factory)
    db = LiveDb(factory)
    yield db

    async def _cleanup():
        async with factory() as session:
            for user_id in db.user_ids:
                user = await session.get(User, user_id)
                if user is not None:
                    await session.delete(user)
            await session.commit()
        await engine.dispose()

    run(_cleanup())
