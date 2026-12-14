-- Nudges Phase 2.b: commitment columns on deadline_suggestions + suggestion_preferences
-- (alembic d4e8a1c6b2f9, after b7d3f1a9c2e4). Re-runnable (IF NOT EXISTS), no BEGIN/COMMIT,
-- safe in the Railway dashboard Query box. Additive: existing rows become category 'deadline'.
ALTER TABLE deadline_suggestions ADD COLUMN IF NOT EXISTS category VARCHAR(12) NOT NULL DEFAULT 'deadline';
ALTER TABLE deadline_suggestions ADD COLUMN IF NOT EXISTS counterparty_display VARCHAR(320);
ALTER TABLE deadline_suggestions ADD COLUMN IF NOT EXISTS counterparty_address VARCHAR(320);
ALTER TABLE deadline_suggestions ADD COLUMN IF NOT EXISTS due_expression TEXT;
ALTER TABLE deadline_suggestions ADD COLUMN IF NOT EXISTS subject VARCHAR(300);
ALTER TABLE deadline_suggestions ADD COLUMN IF NOT EXISTS date_assumption VARCHAR(120);
ALTER TABLE deadline_suggestions ADD COLUMN IF NOT EXISTS sensitive BOOLEAN NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS ix_deadline_suggestions_user_cat_thread ON deadline_suggestions (user_id, category, gmail_thread_id);
CREATE TABLE IF NOT EXISTS suggestion_preferences (
    user_id UUID NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    category VARCHAR(12) NOT NULL,
    disclosed_at TIMESTAMP WITH TIME ZONE,
    suppressed_at TIMESTAMP WITH TIME ZONE,
    PRIMARY KEY (user_id, category)
);
UPDATE alembic_version SET version_num = 'd4e8a1c6b2f9' WHERE version_num = 'b7d3f1a9c2e4';
