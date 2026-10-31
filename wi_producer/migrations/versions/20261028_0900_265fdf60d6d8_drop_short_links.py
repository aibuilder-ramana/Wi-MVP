"""drop short_links

Confirmed dead: no SQLAlchemy model was ever defined for this table (no
wi_data_access/models/ entry) and no code anywhere reads or writes to
it. The 10 rows that existed were all from a single day over a month
ago (2026-09-29) - shortened wa.me links with prefilled "Hi {name}, Wi
mentioned you..." text, matching the Circle carousel's "Message"
button. carousel_cards.py's build_circle_cards now builds that same
wa.me link directly inline (no shortening step) - an earlier version of
that feature must have shortened these links (likely to fit a URL
length limit on the card button) and was since simplified to skip that
step, leaving this table orphaned.

Revision ID: 265fdf60d6d8
Revises: a48f18e9a9bd
Create Date: 2026-10-28 09:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '265fdf60d6d8'
down_revision: Union[str, None] = 'a48f18e9a9bd'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_table('short_links')


def downgrade() -> None:
    op.create_table(
        'short_links',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('code', sa.String(length=16), nullable=False),
        sa.Column('target_url', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code', name='uq_short_links_code'),
    )
