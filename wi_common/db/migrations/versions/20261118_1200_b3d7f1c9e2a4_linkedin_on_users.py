"""LinkedIn profile moves onto users; user_linkedin_profiles is dropped

There was only ever one current profile per user, so it lives on the user
row now: linkedin_url, linkedin_source, linkedin_profile (the same JSON as
profile_data), linkedin_raw_snippet and linkedin_updated_at. Every existing
row is copied over before the old table is dropped; downgrade copies them
back.

Revision ID: b3d7f1c9e2a4
Revises: a8c4e2f6b1d9
Create Date: 2026-11-18 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'b3d7f1c9e2a4'
down_revision: Union[str, None] = 'a8c4e2f6b1d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('linkedin_url', sa.String(length=512), nullable=True))
    op.add_column('users', sa.Column('linkedin_source', sa.String(length=50), nullable=True))
    op.add_column('users', sa.Column('linkedin_profile', postgresql.JSONB(), nullable=True))
    op.add_column('users', sa.Column('linkedin_raw_snippet', sa.Text(), nullable=True))
    op.add_column('users', sa.Column('linkedin_updated_at', sa.DateTime(timezone=True), nullable=True))
    op.execute(
        """
        UPDATE users u SET
            linkedin_url = p.linkedin_url,
            linkedin_source = p.source,
            linkedin_profile = p.profile_data,
            linkedin_raw_snippet = p.raw_snippet,
            linkedin_updated_at = p.updated_at
        FROM user_linkedin_profiles p
        WHERE p.user_id = u.id
        """
    )
    op.drop_table('user_linkedin_profiles')


def downgrade() -> None:
    op.create_table(
        'user_linkedin_profiles',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('linkedin_url', sa.String(length=512), nullable=False),
        sa.Column('source', sa.String(length=50), nullable=False),
        sa.Column('profile_data', postgresql.JSONB(), nullable=False),
        sa.Column('raw_snippet', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'),
    )
    op.execute(
        """
        INSERT INTO user_linkedin_profiles
            (user_id, linkedin_url, source, profile_data, raw_snippet, created_at, updated_at)
        SELECT id, linkedin_url, COALESCE(linkedin_source, 'unknown'), COALESCE(linkedin_profile, '{}'::jsonb),
               linkedin_raw_snippet, COALESCE(linkedin_updated_at, now()), COALESCE(linkedin_updated_at, now())
        FROM users WHERE linkedin_url IS NOT NULL
        """
    )
    op.drop_column('users', 'linkedin_updated_at')
    op.drop_column('users', 'linkedin_raw_snippet')
    op.drop_column('users', 'linkedin_profile')
    op.drop_column('users', 'linkedin_source')
    op.drop_column('users', 'linkedin_url')
