-- Reverts nudges-phase2b-migration-up.sql. Only run if the commitments code is NOT deployed.
DROP TABLE IF EXISTS suggestion_preferences;
DROP INDEX IF EXISTS ix_deadline_suggestions_user_cat_thread;
ALTER TABLE deadline_suggestions DROP COLUMN IF EXISTS sensitive;
ALTER TABLE deadline_suggestions DROP COLUMN IF EXISTS date_assumption;
ALTER TABLE deadline_suggestions DROP COLUMN IF EXISTS subject;
ALTER TABLE deadline_suggestions DROP COLUMN IF EXISTS due_expression;
ALTER TABLE deadline_suggestions DROP COLUMN IF EXISTS counterparty_address;
ALTER TABLE deadline_suggestions DROP COLUMN IF EXISTS counterparty_display;
ALTER TABLE deadline_suggestions DROP COLUMN IF EXISTS category;
UPDATE alembic_version SET version_num = 'b7d3f1a9c2e4' WHERE version_num = 'd4e8a1c6b2f9';
