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

from wi_common.db.models import DeadlineIntakeStat, DeadlineSuggestion

pytestmark = pytest.mark.asyncio
MIGRATION = glob.glob(os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "wi_common", "db", "migrations", "versions", "*_add_deadline_suggestions.py"))


def load():
    assert len(MIGRATION) == 1
    spec = importlib.util.spec_from_file_location("deadline_migration", MIGRATION[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def run_migration(db, direction):
    migration = load()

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
        await conn.execute(text("DROP TABLE IF EXISTS deadline_suggestions, deadline_intake_stats"))
    await run_migration(db, "upgrade")
    found = await reflect(db)
    table = DeadlineSuggestion.__table__

    assert set(found["columns"]) == {c.name for c in table.columns}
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

    await run_migration(db, "downgrade")
    async with db._engine.connect() as conn:
        left = (await conn.execute(text(
            "SELECT to_regclass('deadline_suggestions'), to_regclass('deadline_intake_stats')"))).one()
    assert left == (None, None)


async def test_the_migration_is_chained_after_the_current_head():
    migration = load()
    assert migration.down_revision == "c9a4e7f21d38" and migration.revision == "b7d3f1a9c2e4"
