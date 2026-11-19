"""Shared fakes for wi_rag's tests: a scripted LLM client (never a real
provider) and a disposable Postgres (NUDGES_TEST_DATABASE_URL - DB tests are
skipped without it, and refuse to run against anything that isn't clearly a
throwaway database)."""
import os
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
import pytest_asyncio

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")


class FakeLLM:
    """Stands in for an llm_gateway LLMClient. Replies are consumed in order;
    the last one repeats. A reply that is an exception is raised instead."""

    def __init__(self, *replies):
        self.replies = list(replies) or [""]
        self.calls: list[SimpleNamespace] = []

    def script(self, *replies):
        self.replies = list(replies)
        return self

    def complete(self, system, prompt, max_tokens, response_format=None, temperature=None, **kwargs):
        self.calls.append(SimpleNamespace(
            system=system, prompt=prompt, max_tokens=max_tokens,
            response_format=kwargs.get("response_format", response_format),
            temperature=kwargs.get("temperature", temperature),
        ))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, BaseException):
            raise reply
        return reply


@pytest.fixture
def fake_llm():
    return FakeLLM()


@pytest_asyncio.fixture
async def pg():
    """A stand-in for wi_common's db_manager over a disposable Postgres, with
    the tables wi_rag reads/writes created and emptied. Patch it in with
    monkeypatch.setattr(module, "db_manager", pg)."""
    if not TEST_URL:
        pytest.skip("set NUDGES_TEST_DATABASE_URL to a disposable Postgres")
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    from wi_common.db.models import Base, GoogleConnection, IngestionDocument, SyncJob, TopicAlias, TopicLink, User
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # these tests TRUNCATE - never a real database
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    tables = [User, GoogleConnection, SyncJob, TopicAlias, TopicLink, IngestionDocument]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        await conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)

    class _TestDB:
        @asynccontextmanager
        async def session(self):
            async with factory() as session:
                try:
                    yield session
                    await session.commit()
                except Exception:
                    await session.rollback()
                    raise

        async def user(self, **fields):
            """A users row - returns its id."""
            user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex[:8]}@example.test", invite_code=uuid.uuid4().hex[:8], **fields)
            async with self.session() as session:
                session.add(user)
            return user.id

        async def connection(self, user_id, google_email="me@example.test", **fields):
            """A google_connections row - returns its id."""
            connection = GoogleConnection(
                id=uuid.uuid4(), user_id=user_id, google_subject_id=uuid.uuid4().hex,
                google_email=google_email, encrypted_refresh_token="x", **fields,
            )
            async with self.session() as session:
                session.add(connection)
            return connection.id

        async def add(self, *rows):
            async with self.session() as session:
                session.add_all(rows)

    yield _TestDB()
    await engine.dispose()

