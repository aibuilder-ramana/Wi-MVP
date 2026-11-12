"""Stale-code guard: a service refuses to start when the database is on a
migration its code does not have."""
import pytest

from wi_common.db import schema_guard


def test_every_migration_file_is_known():
    revisions = schema_guard.known_revisions()
    files = list(schema_guard.VERSIONS_DIR.glob("*.py"))
    assert len(revisions) == len([f for f in files if "revision" in f.read_text()])
    assert {"c5f2a7e9d1b3", "e7a3b9c2f4d6", "f1b2c3d4e5a6"} <= revisions


@pytest.mark.asyncio
async def test_code_older_than_the_database_refuses_to_start(monkeypatch):
    async def newer():
        return "ffffffffffff"
    monkeypatch.setattr(schema_guard, "database_revision", newer)
    with pytest.raises(schema_guard.StaleCodeError, match="older than the database"):
        await schema_guard.ensure_code_matches_database("wi-test")


@pytest.mark.asyncio
async def test_a_known_revision_starts(monkeypatch):
    async def known():
        return "f1b2c3d4e5a6"
    monkeypatch.setattr(schema_guard, "database_revision", known)
    await schema_guard.ensure_code_matches_database("wi-test")


@pytest.mark.asyncio
async def test_a_fresh_database_without_alembic_starts(monkeypatch):
    async def none():
        return ""
    monkeypatch.setattr(schema_guard, "database_revision", none)
    await schema_guard.ensure_code_matches_database("wi-test")
