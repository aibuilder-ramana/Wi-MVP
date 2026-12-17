"""Mark synthetic experts explicitly and backfill the existing demo rows.

New and real experts default to false. Existing demos are recognised by the
same unambiguous signals their seed scripts and demo inbox used: example.com
demo addresses, reserved fictional phone numbers, and explicit demo/not-real
profile text.

Revision ID: d6f8a2c4e1b3
Revises: c4e6a8b0d2f1
Create Date: 2026-12-17 15:00:00.000000

"""
from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d6f8a2c4e1b3"
down_revision: str | None = "c4e6a8b0d2f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "experts",
        sa.Column("is_dummy", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.execute(
        """
        UPDATE experts AS expert
           SET is_dummy = true
          FROM users AS account
         WHERE account.id = expert.user_id
           AND (
               lower(coalesce(expert.email, '')) ~ '^demo\\..+@example\\.com$'
               OR coalesce(account.phone_number, '') ~ '^\\+155501[0-9]{5}$'
               OR lower(coalesce(expert.profile ->> 'headline', '')) LIKE '%demo expert%'
               OR lower(coalesce(expert.profile ->> 'about', '')) LIKE '%not a real person%'
               OR lower(coalesce(expert.about_you ->> 'answer', '')) LIKE '%not a real person%'
           )
        """
    )


def downgrade() -> None:
    op.drop_column("experts", "is_dummy")
