"""Shared disposable-Postgres helper for the DB-backed tests in this folder.

Binds wi_common's db_manager to NUDGES_TEST_DATABASE_URL for the length of one
test, creating just the tables that test needs and emptying users (which
cascades to everything keyed off it). Tests using it are skipped when the
variable is unset; the URL must name a throwaway database
(assert_disposable_database), because this TRUNCATEs.
"""
import os
import uuid
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
if TEST_URL:
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)

needs_db = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@asynccontextmanager
async def bound_database(*models):
    """Yields wi_common's db_manager pointed at the test database, with the
    tables for `models` (plus users) created and every user row gone."""
    from wi_common.db.models import Base, User
    from wi_common.db.session import db_manager

    assert TEST_URL
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    tables = [User.__table__, *(m.__table__ for m in models)]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
        await conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False,
    )
    try:
        yield db_manager
    finally:
        db_manager._engine, db_manager._session_factory = previous
        await engine.dispose()


async def add_user(db_manager, phone_number: str | None = "+14155550123", **fields) -> uuid.UUID:
    from wi_common.db.models import User

    user_id = uuid.uuid4()
    async with db_manager.session() as session:
        session.add(User(id=user_id, phone_number=phone_number, preferences={},
                         invite_code=uuid.uuid4().hex[:8], **fields))
    return user_id
