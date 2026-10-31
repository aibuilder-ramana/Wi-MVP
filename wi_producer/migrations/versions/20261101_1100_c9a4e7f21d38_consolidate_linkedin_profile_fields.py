"""consolidate linkedin profile fields into one json column

user_linkedin_profiles had just been created (f3b8d2a6e721) with one
column per extracted field - collapsed here into a single profile_data
JSONB column holding the whole key-value result instead, per explicit
direction. No real rows exist yet (the feature is still behind an
off-by-default flag), so this is a plain column swap, not a backfill.

Revision ID: c9a4e7f21d38
Revises: f3b8d2a6e721
Create Date: 2026-11-01 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c9a4e7f21d38'
down_revision: Union[str, None] = 'f3b8d2a6e721'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column('user_linkedin_profiles', 'name')
    op.drop_column('user_linkedin_profiles', 'headline')
    op.drop_column('user_linkedin_profiles', 'location')
    op.drop_column('user_linkedin_profiles', 'work_experience')
    op.drop_column('user_linkedin_profiles', 'education')
    op.drop_column('user_linkedin_profiles', 'skills')
    op.drop_column('user_linkedin_profiles', 'summary')
    op.add_column('user_linkedin_profiles', sa.Column('profile_data', postgresql.JSONB(), nullable=False, server_default='{}'))
    op.alter_column('user_linkedin_profiles', 'profile_data', server_default=None)


def downgrade() -> None:
    op.drop_column('user_linkedin_profiles', 'profile_data')
    op.add_column('user_linkedin_profiles', sa.Column('name', sa.String(length=255), nullable=True))
    op.add_column('user_linkedin_profiles', sa.Column('headline', sa.String(length=500), nullable=True))
    op.add_column('user_linkedin_profiles', sa.Column('location', sa.String(length=255), nullable=True))
    op.add_column('user_linkedin_profiles', sa.Column('work_experience', postgresql.JSONB(), nullable=False, server_default='[]'))
    op.add_column('user_linkedin_profiles', sa.Column('education', postgresql.JSONB(), nullable=False, server_default='[]'))
    op.add_column('user_linkedin_profiles', sa.Column('skills', postgresql.JSONB(), nullable=False, server_default='[]'))
    op.add_column('user_linkedin_profiles', sa.Column('summary', sa.Text(), nullable=True))
    for col in ('work_experience', 'education', 'skills'):
        op.alter_column('user_linkedin_profiles', col, server_default=None)
