"""One current Google grant per user. Historical disconnections remain available."""
import sqlalchemy as sa
from alembic import op

revision = "d8a346b512ec"
down_revision = "c5e9a2d4f7b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Do not pick a winner or revoke anyone's account automatically.
    op.execute("""
        DO $$
        BEGIN
          IF EXISTS (SELECT user_id FROM google_connections WHERE status <> 'DISCONNECTED'
                     GROUP BY user_id HAVING count(*) > 1) THEN
            RAISE EXCEPTION 'Multiple current Google accounts found. Resolve conflicts before migration.';
          END IF;
        END $$;
    """)
    op.create_index("uq_google_current_user", "google_connections", ["user_id"],
                    unique=True, postgresql_where=sa.text("status <> 'DISCONNECTED'"))


def downgrade() -> None:
    op.drop_index("uq_google_current_user", table_name="google_connections")
