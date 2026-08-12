"""On-device vector store: sqlite-vec loaded into the app's SQLite database.

Reads/writes the `vec_document_embeddings` table defined in
storage/schema.sql, through the same on-device database file the Android app's
Room layer uses (opened here via a path Chaquopy passes in from Kotlin) —
never a second, duplicated store. Per CRITERIA.md, nothing here ever leaves
the device.

Embedding function: `embed()` below is a deterministic, dependency-free
feature-hashing embedding (no network call, no bundled ML model) — a
placeholder that keeps retrieval genuinely on-device and testable now. Swap
it for a real on-device sentence embedding model later; every other function
here is agnostic to that choice as long as the output stays EMBEDDING_DIM
floats.
"""

import hashlib
import math
import re
import sqlite3
import struct

try:
    import sqlite_vec

    HAVE_SQLITE_VEC = True
except ImportError:
    # No Android wheel exists for sqlite-vec, so Chaquopy builds must run in
    # pure-Python mode: embeddings are stored as float32 blobs in a plain
    # table and KNN runs here instead of in the vec0 virtual table.
    HAVE_SQLITE_VEC = False

EMBEDDING_DIM = 384
TABLE = "vec_document_embeddings"

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _pack(values: list[float]) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)


def _unpack(blob: bytes) -> list[float]:
    return list(struct.unpack(f"<{len(blob) // 4}f", blob))


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create the vec table if it doesn't exist yet — idempotent, safe to call every connect.

    Room (mobile/android/.../data/WiDatabase.kt) owns the relational tables in
    storage/schema.sql; this table is the one piece of schema Python owns,
    since only sqlite-vec (loaded here) knows how to define a vec0 virtual
    table. Kotlin never needs to know this table exists.
    """
    if HAVE_SQLITE_VEC:
        conn.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {TABLE} USING vec0("
            f"embedding float[{EMBEDDING_DIM}], source_table TEXT, source_id INTEGER, chunk_text TEXT)"
        )
    else:
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS {TABLE} ("
            f"id INTEGER PRIMARY KEY, embedding BLOB NOT NULL, "
            f"source_table TEXT, source_id INTEGER, chunk_text TEXT)"
        )
    conn.commit()


def connect(db_path: str) -> sqlite3.Connection:
    """Open the on-device SQLite file, load sqlite-vec, and ensure the vec table exists."""
    conn = sqlite3.connect(db_path)
    if HAVE_SQLITE_VEC:
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
    ensure_schema(conn)
    return conn


def embed(text: str) -> list[float]:
    """Deterministic feature-hashing embedding — see module docstring."""
    vec = [0.0] * EMBEDDING_DIM
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[bucket] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def upsert_embedding(conn: sqlite3.Connection, source_table: str, source_id: int, chunk_text: str) -> None:
    embedding = embed(chunk_text)
    if HAVE_SQLITE_VEC:
        conn.execute(
            f"INSERT INTO {TABLE} (embedding, source_table, source_id, chunk_text) VALUES (?, ?, ?, ?)",
            (sqlite_vec.serialize_float32(embedding), source_table, source_id, chunk_text),
        )
    else:
        conn.execute(
            f"INSERT INTO {TABLE} (embedding, source_table, source_id, chunk_text) VALUES (?, ?, ?, ?)",
            (_pack(embedding), source_table, source_id, chunk_text),
        )
    conn.commit()


def _l2_distance(a: list[float], b: list[float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def query_similar(conn: sqlite3.Connection, query_text: str, k: int = 5) -> list[dict]:
    query_embedding = embed(query_text)
    if HAVE_SQLITE_VEC:
        rows = conn.execute(
            f"""
            SELECT source_table, source_id, chunk_text, distance
            FROM {TABLE}
            WHERE embedding MATCH ? AND k = ?
            ORDER BY distance
            """,
            (sqlite_vec.serialize_float32(query_embedding), k),
        ).fetchall()
        return [
            {"source_table": r[0], "source_id": r[1], "chunk_text": r[2], "distance": r[3]}
            for r in rows
        ]
    scanned = conn.execute(
        f"SELECT id, embedding, source_table, source_id, chunk_text FROM {TABLE}"
    ).fetchall()
    ranked = sorted(
        (
            {
                "source_table": r[2],
                "source_id": r[3],
                "chunk_text": r[4],
                "distance": _l2_distance(query_embedding, _unpack(r[1])),
            }
            for r in scanned
        ),
        key=lambda item: item["distance"],
    )
    return ranked[:k]
