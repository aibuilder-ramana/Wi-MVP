-- Rolls back nudges Phase 2.a's two tables. Drops all suggestion rows. Re-runnable.
DROP TABLE IF EXISTS deadline_intake_stats;

DROP INDEX IF EXISTS ix_deadline_suggestions_nudge;

DROP INDEX IF EXISTS ix_deadline_suggestions_user_sender_due;

DROP INDEX IF EXISTS ix_deadline_suggestions_status_created;

DROP TABLE IF EXISTS deadline_suggestions;

UPDATE alembic_version SET version_num='c9a4e7f21d38' WHERE version_num = 'b7d3f1a9c2e4';
