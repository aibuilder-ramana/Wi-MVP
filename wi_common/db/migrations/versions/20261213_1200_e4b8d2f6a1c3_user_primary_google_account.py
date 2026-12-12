"""user primary google account

Revision ID: e4b8d2f6a1c3
Revises: c3a7e9f1b2d4
Create Date: 2026-12-13 12:00:00.000000

The account's primary Google account: Google's permanent id (the OIDC
"sub") of the Google account the user signs in with. One Google account is
primary for at most one Wi account (unique). The account's other Google
accounts stay in google_connections (Gmail and Calendar access). NULL until
the user signs in with Google or connects one. Only one nullable column and
its unique index are added; nothing existing is altered.
"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e4b8d2f6a1c3"
down_revision: str | None = "c3a7e9f1b2d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.String(length=255), nullable=True))
    op.create_index("ix_users_google_sub", "users", ["google_sub"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_users_google_sub", table_name="users")
    op.drop_column("users", "google_sub")
