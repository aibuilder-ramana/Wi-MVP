"""Wi Credits phase 1. Deploy with billing off before running this revision."""
from alembic import op

revision = "a7bc0d319ef4"
down_revision = "f4c8d2e1a7b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE credit_wallets (
            user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            balance numeric(18,8) NOT NULL DEFAULT 0 CONSTRAINT ck_credit_balance CHECK (balance >= 0),
            welcome_pending numeric(18,8) NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE credit_transactions (
            id bigserial PRIMARY KEY, user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            kind varchar(12) NOT NULL CONSTRAINT ck_credit_kind CHECK (kind IN ('grant','call','charge','topup','purchase')),
            credits numeric(18,8) NOT NULL DEFAULT 0, balance_after numeric(18,8),
            request_id uuid, channel varchar(12), activity varchar(32), feature varchar(64), model varchar(128),
            input_tokens integer, cached_tokens integer, cache_write_tokens integer, audio_tokens integer, output_tokens integer,
            cost_usd numeric(18,10), price_version varchar(16), reference varchar(255), note varchar(255),
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_credit_call CHECK (kind != 'call' OR (credits = 0 AND cost_usd >= 0
                AND cost_usd IS NOT NULL AND request_id IS NOT NULL)),
            CONSTRAINT ck_credit_charge CHECK (kind != 'charge' OR (credits <= 0 AND request_id IS NOT NULL))
        )
    """)
    op.execute("CREATE UNIQUE INDEX uq_credit_grant ON credit_transactions(user_id, activity) WHERE kind='grant'")
    op.execute("CREATE UNIQUE INDEX uq_credit_charge ON credit_transactions(request_id) WHERE kind='charge'")
    op.execute("CREATE UNIQUE INDEX uq_credit_call ON credit_transactions(reference) WHERE kind='call'")
    op.execute("CREATE UNIQUE INDEX uq_credit_topup ON credit_transactions(reference) WHERE kind='topup'")
    op.execute("CREATE INDEX ix_credit_user_time ON credit_transactions(user_id, created_at, id)")
    op.execute("CREATE INDEX ix_credit_request ON credit_transactions(request_id) WHERE request_id IS NOT NULL")
    op.execute("ALTER TABLE llm_usage ALTER COLUMN cost_usd TYPE numeric(18,10)")
    op.execute("ALTER TABLE llm_daily_spend ALTER COLUMN cost_usd TYPE numeric(18,10)")
    backfill()


def backfill() -> None:
    # Snapshot of launch policy. ON CONFLICT updates balances only for newly inserted grants.
    op.execute("""
        WITH grants AS (
            INSERT INTO credit_transactions(user_id, kind, activity, credits)
            SELECT u.id, 'grant', g.activity, g.credits
            FROM users u LEFT JOIN experts e ON e.user_id = u.id
            CROSS JOIN (VALUES ('welcome',200),('expert_welcome',300)) AS g(activity, credits)
            WHERE u.status = 'ACTIVE' AND NOT COALESCE(u.preferences @> jsonb_build_object('guest', true),false)
              AND (g.activity = 'welcome' OR (NOT e.is_dummy AND e.lifecycle IN ('registered','silver','gold')))
            ON CONFLICT DO NOTHING RETURNING user_id, credits
        )
        INSERT INTO credit_wallets(user_id, balance, welcome_pending)
        SELECT user_id, sum(credits), sum(credits) FROM grants GROUP BY user_id
        ON CONFLICT (user_id) DO UPDATE SET balance = credit_wallets.balance + EXCLUDED.balance,
            welcome_pending = credit_wallets.welcome_pending + EXCLUDED.welcome_pending, updated_at = now()
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE llm_usage ALTER COLUMN cost_usd TYPE numeric(14,6)")
    op.execute("ALTER TABLE llm_daily_spend ALTER COLUMN cost_usd TYPE numeric(12,6)")
    op.drop_table("credit_transactions")
    op.drop_table("credit_wallets")
