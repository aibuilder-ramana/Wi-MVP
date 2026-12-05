"""user location: area, city and country on users (never a street or house
number - data minimisation). Additive and nullable: nothing reads them
until the code that uses them is deployed.

Revision ID: b8e2f4a6c1d3
Revises: a7d3e9f1c2b4
Create Date: 2026-11-28 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b8e2f4a6c1d3'
down_revision: Union[str, None] = 'a7d3e9f1c2b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('location_area', sa.String(length=80), nullable=True))
    op.add_column('users', sa.Column('location_city', sa.String(length=80), nullable=True))
    op.add_column('users', sa.Column('location_country', sa.String(length=60), nullable=True))
    op.add_column('users', sa.Column('location_updated_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'location_updated_at')
    op.drop_column('users', 'location_country')
    op.drop_column('users', 'location_city')
    op.drop_column('users', 'location_area')
