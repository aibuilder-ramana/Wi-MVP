"""An expert's public page by name: experts.public_slug (owner, 2026-12-18).

/experts/p/gourav-singal instead of /experts/p/<uuid>; a name already taken gets
the next number (gourav-singal-2). Unique, nullable: an expert gets one when the
sign-up finishes. Experts who already finished get one here, oldest first, so the
first person with a name keeps the plain one. Links by id keep working.

Revision ID: e2a7c9f1b4d6
Revises: d6f8a2c4e1b3
Create Date: 2026-12-18 12:00:00.000000

"""
import re
import unicodedata
from typing import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e2a7c9f1b4d6"
down_revision: str | None = "d6f8a2c4e1b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base(first: str | None, last: str | None) -> str:
    # The same rule as wi_expert/expert_onboarding/slugs.py base_slug (kept here: migrations import no app code).
    text = unicodedata.normalize("NFKD", f"{first or ''} {last or ''}").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-") or "expert"


def upgrade() -> None:
    op.add_column("experts", sa.Column("public_slug", sa.String(80), nullable=True))
    op.create_unique_constraint("uq_experts_public_slug", "experts", ["public_slug"])
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT id, first_name, last_name FROM experts WHERE lifecycle <> 'onboarding' ORDER BY created_at, id"
    )).all()
    taken: set[str] = set()
    for expert_id, first, last in rows:
        base = _base(first, last)
        slug, n = base, 2
        while slug in taken:
            slug, n = f"{base}-{n}", n + 1
        taken.add(slug)
        bind.execute(sa.text("UPDATE experts SET public_slug = :slug WHERE id = :id"), {"slug": slug, "id": expert_id})


def downgrade() -> None:
    op.drop_constraint("uq_experts_public_slug", "experts", type_="unique")
    op.drop_column("experts", "public_slug")
