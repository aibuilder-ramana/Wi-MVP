"""Merge the two heads: expert onboarding (c7d2e8f4a6b3) and
user_profile_imports (a7d2c9e4b6f1). Both branched from f3c8a1d5e7b9 and
landed on main the same day (#212, #228); with two heads `alembic upgrade
head` refuses to run. No schema change.

Revision ID: d4b6e2a8c1f5
Revises: c7d2e8f4a6b3, a7d2c9e4b6f1
Create Date: 2026-12-05 11:00:00.000000

"""
from typing import Sequence, Union


revision: str = 'd4b6e2a8c1f5'
down_revision: Union[str, Sequence[str], None] = ('c7d2e8f4a6b3', 'a7d2c9e4b6f1')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
