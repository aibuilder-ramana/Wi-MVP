"""Topic alias ledger - lets the same real subject be found under any of
the several different names it's actually been called, without ever
forcing one canonical name at write time.

Built after reviewing Instinct's (supermemory.ai) file-based memory
architecture, 2026-10: its records carry an explicit alias list rather
than trying to pick one correct name per fact as it's written, and a
query matches against any of them - a query for "takeout" finds a
"dining" file purely because "takeout" is a registered alias. Directly
applicable here: this project's own write-time canonicalization attempt
(grounding the topic extractor against already-known names, see
topics/extractor.py's prior docstring) fixed the fragmentation it was
built for (the same real "Lisbon offsite" thread getting three different
names across its own episodes) but introduced a worse failure - an
unrelated "car registration renewal" nearly got merged onto an existing
"Car Loan Refinancing" topic, and a genuinely NEW topic ("Reykjavik
offsite") twice snapped onto a different, wrong EXISTING name instead of
getting its own, specifically because forcing a same-or-different
judgment call at write time, under per-episode time pressure with
incomplete context, is inherently riskier than making that same judgment
later, in a batch, with every real topic name visible at once.

This table is that later, lower-stakes batch judgment: normalize_topic_
names.py (wi_consumers/wi_rag/wi_rag_testing/expertise_demo_data/scripts/) looks at ALL of a user's real
topic names together and proposes alias clusters - "Lisbon Offsite" and
"Team Offsite" (and the graph's own "team offsite") get linked as
aliases of one canonical topic, without renaming or merging anything
that already exists. Getting one alias wrong here is cheap to fix (drop
one row); a wrong merge at write time is not. extract_topics() itself
(topics/extractor.py) no longer tries to force reuse of an existing name
at all - every new mention just gets whatever specific name honestly
fits it, and this table is what later recognizes several specific names
as the same real thing, read-time only.
"""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin


class TopicAlias(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "topic_aliases"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # The name normalize_topic_names.py picked as this cluster's display
    # name - itself always has a row here too (alias == canonical_topic),
    # so "every alias of X" is one simple query, never a special case for
    # the canonical name itself.
    canonical_topic: Mapped[str] = mapped_column(String(255), nullable=False)
    alias: Mapped[str] = mapped_column(String(255), nullable=False)
    created_by: Mapped[str] = mapped_column(String(32), nullable=False, default="normalize_topic_names")

    __table_args__ = (
        UniqueConstraint("user_id", "alias", name="uq_user_alias"),
        Index("ix_topic_aliases_user_canonical", "user_id", "canonical_topic"),
    )
