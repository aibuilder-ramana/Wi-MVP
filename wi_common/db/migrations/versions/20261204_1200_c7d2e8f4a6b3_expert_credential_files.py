"""Wi Experts: the certificate file of a credential, for registers that
can't be looked up online (decision log D15). Additive: one new table,
nothing reads it until the expert onboarding API is deployed behind its
flags. Rows are deleted as soon as our team records the check.

Revision ID: c7d2e8f4a6b3
Revises: a9c4e2f7b1d8
Create Date: 2026-12-04 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7d2e8f4a6b3'
down_revision: Union[str, None] = 'a9c4e2f7b1d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'expert_credential_files',
        sa.Column('credential_id', sa.UUID(as_uuid=True),
                  sa.ForeignKey('expert_credentials.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('content_type', sa.String(length=64), nullable=False),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('expert_credential_files')
