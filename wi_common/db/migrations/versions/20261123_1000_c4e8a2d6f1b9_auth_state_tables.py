"""auth state tables: single-use login codes, used link tokens and rate-limit
counters for wi_web_service sign-in (CASA 1.1.1, 1.3.x). Additive only:
nothing reads them until the code that uses them is deployed.

Revision ID: c4e8a2d6f1b9
Revises: f9c3b8a1e6d2
Create Date: 2026-11-23 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c4e8a2d6f1b9'
down_revision: Union[str, None] = 'f9c3b8a1e6d2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'auth_login_codes',
        sa.Column('phone_hash', sa.String(length=64), nullable=False),
        sa.Column('code_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('phone_hash'),
    )
    op.create_index('ix_auth_login_codes_expires_at', 'auth_login_codes', ['expires_at'])
    op.create_table(
        'auth_used_tokens',
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('token_hash'),
    )
    op.create_index('ix_auth_used_tokens_expires_at', 'auth_used_tokens', ['expires_at'])
    op.create_table(
        'auth_rate_limits',
        sa.Column('key_hash', sa.String(length=64), nullable=False),
        sa.Column('count', sa.Integer(), nullable=False),
        sa.Column('resets_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('key_hash'),
    )
    op.create_index('ix_auth_rate_limits_resets_at', 'auth_rate_limits', ['resets_at'])


def downgrade() -> None:
    op.drop_index('ix_auth_rate_limits_resets_at', table_name='auth_rate_limits')
    op.drop_table('auth_rate_limits')
    op.drop_index('ix_auth_used_tokens_expires_at', table_name='auth_used_tokens')
    op.drop_table('auth_used_tokens')
    op.drop_index('ix_auth_login_codes_expires_at', table_name='auth_login_codes')
    op.drop_table('auth_login_codes')
