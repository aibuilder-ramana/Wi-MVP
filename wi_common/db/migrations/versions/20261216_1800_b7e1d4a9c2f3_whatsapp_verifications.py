"""whatsapp_verifications: verifying a number by a WhatsApp message the
person sends (expert sign-up). Additive: one new empty table; nothing reads
it until the code that uses it is deployed.

Revision ID: b7e1d4a9c2f3
Revises: a4c8e2f6b9d1
Create Date: 2026-12-16 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b7e1d4a9c2f3'
down_revision: Union[str, None] = 'a4c8e2f6b9d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'whatsapp_verifications',
        sa.Column('id', sa.UUID(as_uuid=True), primary_key=True),
        sa.Column('ref', sa.String(length=9), nullable=False, unique=True),
        sa.Column('purpose', sa.String(length=16), nullable=False),
        sa.Column('phone_number', sa.String(length=20), nullable=False),
        sa.Column('browser_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('from_number', sa.String(length=20), nullable=True),
        sa.Column('resume_hash', sa.String(length=64), nullable=True, unique=True),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('pending', 'verified', 'mismatch')", name='ck_whatsapp_verifications_status'),
    )
    op.create_index('ix_whatsapp_verifications_expires_at', 'whatsapp_verifications', ['expires_at'])


def downgrade() -> None:
    op.drop_index('ix_whatsapp_verifications_expires_at', table_name='whatsapp_verifications')
    op.drop_table('whatsapp_verifications')
