-- Nudges Phase 2.a: deadline_suggestions + deadline_intake_stats (alembic b7d3f1a9c2e4, after c9a4e7f21d38).
-- Re-runnable (IF NOT EXISTS) and without BEGIN/COMMIT, so it is safe in the Railway dashboard Query box.
-- Additive: touches no existing table. The last statement only moves alembic_version if it is still c9a4e7f21d38.
CREATE TABLE IF NOT EXISTS deadline_suggestions (
    id UUID NOT NULL, 
    user_id UUID NOT NULL, 
    source_type VARCHAR(32) NOT NULL, 
    source_id UUID NOT NULL, 
    gmail_thread_id VARCHAR(128), 
    content_hash VARCHAR(128), 
    content_location VARCHAR(512), 
    email_received_at TIMESTAMP WITH TIME ZONE, 
    sender_domain VARCHAR(255), 
    sender_display VARCHAR(320), 
    extractor_version VARCHAR(32), 
    model_name VARCHAR(64), 
    confidence VARCHAR(8), 
    kind VARCHAR(8), 
    action TEXT, 
    amount_text VARCHAR(64), 
    amount_norm VARCHAR(32), 
    account_ref VARCHAR(64), 
    due_date DATE, 
    evidence TEXT, 
    deadline_key VARCHAR(64), 
    status VARCHAR(12) NOT NULL, 
    suppressed_reason VARCHAR(16), 
    tz VARCHAR(64), 
    remind_at TIMESTAMP WITH TIME ZONE, 
    expires_at TIMESTAMP WITH TIME ZONE, 
    sent_at TIMESTAMP WITH TIME ZONE, 
    answered_at TIMESTAMP WITH TIME ZONE, 
    pending_action_id UUID, 
    nudge_id UUID, 
    delivery_state VARCHAR(10) NOT NULL, 
    claimed_by VARCHAR(64), 
    lease_until TIMESTAMP WITH TIME ZONE, 
    attempt_count INTEGER NOT NULL, 
    last_attempt_at TIMESTAMP WITH TIME ZONE, 
    wamid VARCHAR(128), 
    wa_status VARCHAR(12), 
    last_error_code VARCHAR(32), 
    last_error_message TEXT, 
    version INTEGER NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_deadline_suggestion_source UNIQUE (user_id, source_id), 
    UNIQUE (wamid), 
    FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS ix_deadline_suggestions_nudge ON deadline_suggestions (nudge_id);

CREATE INDEX IF NOT EXISTS ix_deadline_suggestions_status_created ON deadline_suggestions (status, created_at);

CREATE INDEX IF NOT EXISTS ix_deadline_suggestions_user_sender_due ON deadline_suggestions (user_id, sender_domain, due_date);

CREATE TABLE IF NOT EXISTS deadline_intake_stats (
    day DATE NOT NULL, 
    outcome VARCHAR(64) NOT NULL, 
    count INTEGER NOT NULL, 
    PRIMARY KEY (day, outcome)
);

UPDATE alembic_version SET version_num='b7d3f1a9c2e4' WHERE version_num = 'c9a4e7f21d38';
