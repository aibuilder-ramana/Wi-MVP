"""Cache for the demo-account "improvised" recommendation flow - that flow
(wi_super_root/expertise/demo_mock.py) was removed 2026-10-12 in favor of
every demo account just running the real pipeline (optionally against a
shared template account, see DemoConfig.expertise_template_user_id), so
these two tables and the models below are now unused dead weight, kept
only because dropping them needs its own Alembic migration against the
real production DB - not done here. Original docstring, for context:
a fully separate, one-off concern from the real expertise-recommendation
tables in expertise.py, kept in its own file so it's obviously removable
if the demo flow ever goes away - which it now has.

Global/shared across every demo account, not per-user (no user_id column)
- deliberate: the point is a consistent, investor-safe narrative every
demo login sees the same way, not a separate fake history per login.

question_embedding is looked up by cosine distance (pgvector's
`<=>` operator via Vector.cosine_distance) to catch a paraphrase of a
question already answered, not just an exact repeat - "who's good with
budgeting" and "any budget experts in my network" should hit the same
cached answer rather than each spinning up a fresh LLM call and (worse)
a fresh, inconsistent-looking fake person.
"""
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin

# Matches OpenAI text-embedding-3-small's real output width (see
# llm_gateway/clients/embeddings.py) - the feature-hash fallback used when
# no API key is configured pads/truncates to DEFAULT_DIM=384 instead, so
# this column assumes the real embedding model is configured wherever this
# cache is actually used; a mismatched width fails loudly at insert time
# rather than silently comparing incompatible vectors.
EMBEDDING_DIM = 1536


class DemoRecommendationCache(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "demo_recommendation_cache"

    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    question_embedding: Mapped[list] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, nullable=False)


class DemoAnswerCache(Base, UUIDMixin, TimestampMixin):
    """Same shape and reasoning as DemoRecommendationCache above, for the
    separate "main answer" improvised flow (now removed - see this
    module's docstring) - kept in its own table rather than sharing one,
    so a similarity search for "who should I ask about X" could never
    accidentally surface a cached personal-data answer or vice versa.
    """
    __tablename__ = "demo_answer_cache"

    question_text: Mapped[str] = mapped_column(Text, nullable=False)
    question_embedding: Mapped[list] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    answer_text: Mapped[str] = mapped_column(Text, nullable=False)
