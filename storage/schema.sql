-- Wi-MVP canonical on-device SQLite schema.
--
-- This is the single source of truth for the app's local database. The Android app's Room
-- entities (mobile/android/app/src/main/java/com/wi/app/data/) mirror the non-vector tables
-- below; applications/wi_agent/wi_agent/vector_store.py reads and writes vec_document_embeddings
-- through the same on-device file via Chaquopy. One file, no duplicated storage.
--
-- Per CRITERIA.md §1/§5: nothing in this file is ever synced off-device by services/backend.

PRAGMA foreign_keys = ON;

-- Single-row table: the signed-in user's profile. In this MVP, phone/OTP are simulated, so
-- phone_number is stored as entered but never actually verified against a telephony provider.
CREATE TABLE IF NOT EXISTS user_profile (
    id              INTEGER PRIMARY KEY CHECK (id = 1),   -- enforced single row
    first_name      TEXT NOT NULL,
    phone_number    TEXT,
    onboarded_at    INTEGER NOT NULL,                      -- epoch millis, set when privacy screen is completed
    has_imported    INTEGER NOT NULL DEFAULT 0              -- 0/1, drives the "Personalize Wi" promo card
);

-- Assistant-tab chat log. role is 'user' or 'wi'. Ordered by created_at for rendering.
CREATE TABLE IF NOT EXISTS chat_message (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    role            TEXT NOT NULL CHECK (role IN ('user', 'wi')),
    body            TEXT NOT NULL,
    brief_key       TEXT,                                  -- e.g. 'day','recap','travel' — null for free-form chat
    created_at      INTEGER NOT NULL
);

-- User-defined "Wi Briefs" created via the gallery's create form.
CREATE TABLE IF NOT EXISTS custom_brief (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    label           TEXT NOT NULL,
    prompt          TEXT NOT NULL,                          -- fully assembled instruction sent to the LLM
    sources         TEXT NOT NULL DEFAULT '',                -- comma-separated SOURCES chip labels
    cadence         TEXT NOT NULL DEFAULT 'On demand',        -- one of WHENS
    created_at      INTEGER NOT NULL
);

-- Deferred (see docs/screens.md §7): populated only once real on-device ingestion is implemented.
-- Present now so the schema doesn't need a breaking migration when that lands.
CREATE TABLE IF NOT EXISTS imported_contact (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    display_name    TEXT NOT NULL,
    raw_source_ref  TEXT,                                   -- opaque device contact id, never a synced identifier
    imported_at     INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS imported_message (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id      INTEGER REFERENCES imported_contact(id) ON DELETE CASCADE,
    body            TEXT NOT NULL,
    sent_at         INTEGER,
    imported_at     INTEGER NOT NULL
);

-- sqlite-vec virtual table for on-device RAG. One row per embedded chunk, referencing whichever
-- source row it was derived from via (source_table, source_id) rather than a foreign key, since
-- virtual tables can't carry real FK constraints. embedding dimension must match wi_agent's
-- configured embedding model (see applications/wi_agent/wi_agent/vector_store.py).
CREATE VIRTUAL TABLE IF NOT EXISTS vec_document_embeddings USING vec0(
    embedding       float[384],
    source_table    TEXT,
    source_id       INTEGER,
    chunk_text      TEXT
);
