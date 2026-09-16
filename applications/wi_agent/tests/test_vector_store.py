import sqlite3

import pytest
import sqlite_vec

from wi_agent import vector_store


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.enable_load_extension(True)
    sqlite_vec.load(c)
    c.enable_load_extension(False)
    vector_store.ensure_schema(c)
    yield c
    c.close()


def test_ensure_schema_is_idempotent(conn):
    vector_store.ensure_schema(conn)  # second call must not raise
    vector_store.upsert_embedding(conn, "imported_message", 1, "hello")


def test_embed_is_deterministic_and_normalized():
    v1 = vector_store.embed("dinner with mom on saturday")
    v2 = vector_store.embed("dinner with mom on saturday")
    assert v1 == v2
    assert len(v1) == vector_store.EMBEDDING_DIM
    norm = sum(x * x for x in v1) ** 0.5
    assert abs(norm - 1.0) < 1e-6


def test_upsert_and_query_returns_nearest_neighbor(conn):
    vector_store.upsert_embedding(conn, "imported_message", 1, "let's get dinner at the new italian place")
    vector_store.upsert_embedding(conn, "imported_message", 2, "quarterly tax filing deadline is friday")
    vector_store.upsert_embedding(conn, "imported_message", 3, "want to grab dinner tomorrow night")

    results = vector_store.query_similar(conn, "dinner plans this week", k=2)

    assert len(results) == 2
    top_texts = {r["chunk_text"] for r in results}
    assert "quarterly tax filing deadline is friday" not in top_texts
    assert results[0]["distance"] <= results[1]["distance"]
