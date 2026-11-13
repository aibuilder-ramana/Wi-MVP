"""The deadline_suggestions migration builds exactly the table the model
describes, and downgrades cleanly. The full alembic chain needs pgvector,
which the disposable test Postgres does not have, so this runs just this
migration's upgrade()/downgrade() through alembic's own operations API."""
import glob
import importlib.util
import os

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, text

from wi_common.db.models import DeadlineIntakeStat, DeadlineSuggestion, SuggestionPreference

pytestmark = pytest.mark.asyncio
_VERSIONS = os.path.join(os.path.dirname(__file__), "..", "..", "..", "wi_common", "db", "migrations", "versions")
MIGRATION = glob.glob(os.path.join(_VERSIONS, "*_add_deadline_suggestions.py"))
COMMITMENTS = glob.glob(os.path.join(_VERSIONS, "*_add_commitment_suggestions.py"))
# Added by those two migrations, dropped later (c5f2a7e9d1b3: no stored email content).
DROPPED_LATER = {"content_location"}
PHASE_B_COLUMNS = {"category", "counterparty_display", "counterparty_address", "due_expression", "subject", "date_assumption", "sensitive"}


def load(found=None):
    found = MIGRATION if found is None else found
    assert len(found) == 1
    spec = importlib.util.spec_from_file_location("deadline_migration", found[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def run_migration(db, direction, found=None):
    migration = load(found)

    def go(sync_conn):
        with Operations.context(MigrationContext.configure(sync_conn)):
            getattr(migration, direction)()

    async with db._engine.begin() as conn:
        await conn.run_sync(go)


async def reflect(db):
    def inspect_table(sync_conn):
        inspector = inspect(sync_conn)
        return {
            "columns": {c["name"]: c for c in inspector.get_columns("deadline_suggestions")},
            "indexes": {i["name"]: i for i in inspector.get_indexes("deadline_suggestions")},
            "uniques": {u["name"]: u for u in inspector.get_unique_constraints("deadline_suggestions")},
            "pk": inspector.get_pk_constraint("deadline_suggestions")["constrained_columns"],
            "fks": inspector.get_foreign_keys("deadline_suggestions"),
        }

    async with db._engine.connect() as conn:
        return await conn.run_sync(inspect_table)


async def test_the_migration_builds_the_table_the_model_describes_and_downgrades(db):
    async with db._engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS suggestion_preferences, deadline_suggestions, deadline_intake_stats CASCADE"))
    await run_migration(db, "upgrade")
    await run_migration(db, "upgrade", COMMITMENTS)           # 2.a's table, then 2.b's additive change on top
    found = await reflect(db)
    table = DeadlineSuggestion.__table__

    assert set(found["columns"]) - DROPPED_LATER == {c.name for c in table.columns}
    for column in table.columns:
        reflected = found["columns"][column.name]
        assert reflected["nullable"] == column.nullable, column.name
        length = getattr(column.type, "length", None)
        if length:
            assert reflected["type"].length == length, column.name
    assert found["pk"] == ["id"]
    assert [fk["referred_table"] for fk in found["fks"]] == ["users"] and found["fks"][0]["options"].get("ondelete") == "CASCADE"
    plain_indexes = {name: ix for name, ix in found["indexes"].items() if not ix.get("duplicates_constraint")}
    assert {name: ix["column_names"] for name, ix in plain_indexes.items()} == {
        ix.name: [c.name for c in ix.columns] for ix in table.indexes
    }
    unique_in_model = {c.name: [col.name for col in c.columns] for c in table.constraints if c.__class__.__name__ == "UniqueConstraint"}
    unique_in_db = {name: u["column_names"] for name, u in found["uniques"].items()}
    assert unique_in_model["uq_deadline_suggestion_source"] == unique_in_db["uq_deadline_suggestion_source"] == ["user_id", "source_id"]
    assert ["wamid"] in unique_in_db.values()

    stats = DeadlineIntakeStat.__table__
    async with db._engine.connect() as conn:
        reflected = await conn.run_sync(lambda c: {col["name"]: col for col in inspect(c).get_columns("deadline_intake_stats")})
        pk = await conn.run_sync(lambda c: inspect(c).get_pk_constraint("deadline_intake_stats")["constrained_columns"])
    assert set(reflected) == {c.name for c in stats.columns} and pk == ["day", "outcome"]

    async with db._engine.connect() as conn:
        prefs = await conn.run_sync(lambda c: {col["name"]: col for col in inspect(c).get_columns("suggestion_preferences")})
    assert set(prefs) == {c.name for c in SuggestionPreference.__table__.columns}

    await run_migration(db, "downgrade", COMMITMENTS)
    after_b = await reflect(db)
    assert set(after_b["columns"]) - DROPPED_LATER == {c.name for c in table.columns} - PHASE_B_COLUMNS      # exactly 2.a's table again
    async with db._engine.connect() as conn:
        assert (await conn.execute(text("SELECT to_regclass('suggestion_preferences')"))).scalar() is None

    await run_migration(db, "downgrade")
    async with db._engine.connect() as conn:
        left = (await conn.execute(text(
            "SELECT to_regclass('deadline_suggestions'), to_regclass('deadline_intake_stats')"))).one()
    assert left == (None, None)


async def test_existing_rows_become_deadlines_when_the_commitment_columns_arrive(db, make_user):
    user_id, _ = await make_user()
    drop = "DROP TABLE IF EXISTS suggestion_preferences, deadline_suggestions, deadline_intake_stats CASCADE"
    try:
        async with db._engine.begin() as conn:
            await conn.execute(text(drop))
        await run_migration(db, "upgrade")
        async with db._engine.begin() as conn:
            await conn.execute(text(
                "INSERT INTO deadline_suggestions (id, user_id, source_type, source_id, status, delivery_state, attempt_count, version, created_at, updated_at) "
                "VALUES (gen_random_uuid(), :u, 'GMAIL_MESSAGE', gen_random_uuid(), 'PENDING', 'NOT_SENT', 0, 1, now(), now())"), {"u": user_id})
        await run_migration(db, "upgrade", COMMITMENTS)
        async with db._engine.connect() as conn:
            row = (await conn.execute(text("SELECT category, sensitive FROM deadline_suggestions"))).one()
        assert row == ("deadline", False)
    finally:
        async with db._engine.begin() as conn:
            await conn.execute(text(drop))


async def test_the_migration_is_chained_after_the_current_head():
    migration = load()
    assert migration.down_revision == "c9a4e7f21d38" and migration.revision == "b7d3f1a9c2e4"
    after = load(COMMITMENTS)
    assert after.down_revision == "b7d3f1a9c2e4" and after.revision == "d4e8a1c6b2f9"
