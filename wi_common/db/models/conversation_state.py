"""What Wi learned in a conversation that must outlive the chat window (owner, 2026-12-30;
docs/agent/MEMORY_STEP2.md, research: docs/research/reports/Assistant memory and context continuity.md).

clarification_answers - every question Wi asked before answering, with how the user answered:
    answered       they gave it ("Married")
    asked_unknown  they didn't know ("Not sure") - never asked again word for word; Wi states
                   an assumption or offers to help find out
    dontcare       any value is fine ("Any", "Doesn't matter")
    declined       they skipped it ("Just suggest")
  A newer answer to the same fact supersedes the old one (superseded_at); the old row is kept as
  history. scope "task" belongs to one request (topic); "profile" is a lasting fact, also saved
  as a memory by the extraction job.

memory_extraction_jobs - one row per user with talk not yet read for memories. Each message
  pushes due_at forward (the conversation must go quiet first); the worker claims due rows
  with SKIP LOCKED, reads the user's own words since last_turn_at, and adds, updates or ends
  user_memories (agent/memory/user_memories.py). A row survives a restart, unlike an
  in-process timer.
"""
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Computed, DateTime, ForeignKey, Index, Integer, SmallInteger, String, UniqueConstraint, func
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, UUIDMixin

CLARIFICATION_STATUSES = ("answered", "asked_unknown", "dontcare", "declined")
CLARIFICATION_SCOPES = ("task", "profile")


class ClarificationAnswer(UUIDMixin, Base):
    __tablename__ = "clarification_answers"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    # The clarify check's topic for the request ("tax_planning"); facts are looked up by it.
    topic: Mapped[str] = mapped_column(String(80), nullable=False)
    # The request the questions were about, in the user's words (cut to 300).
    request: Mapped[str] = mapped_column(String(300), nullable=False)
    fact: Mapped[str] = mapped_column(String(40), nullable=False)          # "filing_status"
    question: Mapped[str] = mapped_column(String(200), nullable=False)     # as Wi asked it
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    answer: Mapped[str | None] = mapped_column(String(300), nullable=True)  # their words ("Not sure" too)
    scope: Mapped[str] = mapped_column(String(8), nullable=False, server_default="task")
    asked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("status IN ('answered', 'asked_unknown', 'dontcare', 'declined')",
                        name="ck_clarification_answers_status"),
        CheckConstraint("scope IN ('task', 'profile')", name="ck_clarification_answers_scope"),
        # One current answer per fact per topic; superseded ones stay as history.
        Index("uq_clarification_answers_current", "user_id", "topic", "fact", unique=True,
              postgresql_where=sql_text("superseded_at IS NULL")),
        Index("ix_clarification_answers_user_topic", "user_id", "topic"),
    )


class MemoryExtractionJob(Base):
    __tablename__ = "memory_extraction_jobs"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Messages read up to here last time; the next run reads only what came after.
    last_turn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    turns_waiting: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)   # never the user's words
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(),
                                                 onupdate=func.now())

    __table_args__ = (Index("ix_memory_extraction_jobs_due", "due_at"),)


class ChatSearchEntry(UUIDMixin, Base):
    """One message of a kept conversation, for search over past chats (owner,
    2026-12-30: chats are kept; Wi should find what was said months ago).
    The user's own words and Wi's replies, never a turn's Gmail or Calendar
    content (agent/memory/chat/search.py). Rows go with the account, and with
    a web chat when it is deleted."""
    __tablename__ = "chat_search_entries"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    thread_id: Mapped[str] = mapped_column(String(80), nullable=False)
    message_id: Mapped[str] = mapped_column(String(80), nullable=False)
    role: Mapped[str] = mapped_column(String(8), nullable=False)          # user | wi
    said_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    text: Mapped[str] = mapped_column(String(2000), nullable=False)
    search: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english'::regconfig, text)", persisted=True), nullable=True)

    __table_args__ = (
        CheckConstraint("role IN ('user', 'wi')", name="ck_chat_search_entries_role"),
        UniqueConstraint("thread_id", "message_id", name="uq_chat_search_entries_message"),
        Index("ix_chat_search_entries_search", "search", postgresql_using="gin"),
        Index("ix_chat_search_entries_user_time", "user_id", "said_at"),
    )
