"""add user onboarding_step

Nullable string column on users - NULL for every existing row and for
website/OTP signups (unchanged); set/advanced only by the new
WhatsApp-first cold-start onboarding flow (wi_super_root/agent/onboarding.py).
See User.onboarding_step's own docstring for why this is a plain string,
not a Postgres enum, and why has_connected_google() - not this column -
is the real source of truth for "is onboarding done."

Revision ID: acbeed700769
Revises: a1b7c9e3f204
Create Date: 2026-10-26 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'acbeed700769'
down_revision: Union[str, None] = 'a1b7c9e3f204'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('onboarding_step', sa.String(length=30), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'onboarding_step')
