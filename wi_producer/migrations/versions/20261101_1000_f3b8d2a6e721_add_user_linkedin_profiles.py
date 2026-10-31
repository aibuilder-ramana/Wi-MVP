"""add user_linkedin_profiles

One row per user's looked-up LinkedIn profile (wi_linkedin.
lookup_linkedin_profile's result) - re-fetched and overwritten in place
on a later lookup, not a history log. user_id is the primary key
directly, same one-row-per-user shape as nudge_preferences.

Revision ID: f3b8d2a6e721
Revises: e7a2f5c9d816
Create Date: 2026-11-01 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'f3b8d2a6e721'
down_revision: Union[str, None] = 'e7a2f5c9d816'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'user_linkedin_profiles',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('linkedin_url', sa.String(length=512), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=True),
        sa.Column('headline', sa.String(length=500), nullable=True),
        sa.Column('location', sa.String(length=255), nullable=True),
        sa.Column('work_experience', postgresql.JSONB(), nullable=False),
        sa.Column('education', postgresql.JSONB(), nullable=False),
        sa.Column('skills', postgresql.JSONB(), nullable=False),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('source', sa.String(length=50), nullable=False),
        sa.Column('raw_snippet', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'),
    )


def downgrade() -> None:
    op.drop_table('user_linkedin_profiles')
