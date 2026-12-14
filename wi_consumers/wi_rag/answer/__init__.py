"""See /docs/architecture/ARCHITECTURE.md for design rationale.

answer_query runs steps.PIPELINE, an ordered list of Step (see
wi_common.pipeline) - each one reads/writes the shared QueryContext
(context.py). One file per step, under steps/. To change, add, remove, or
reorder a step, see steps/__init__.py.

This package has no demo-specific logic anywhere - PIPELINE runs
identically for every caller. Which account's data to read for a demo
user (its own vs. a shared template) is decided entirely by the caller
before answer_query is ever invoked - see wi_demo/pipeline.py's
compute_answer and wi_super_root/whatsapp/turns.py's early
is_demo_user branch.
"""
import uuid
from typing import Optional

from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.pipeline import run_pipeline
from wi_common.utils.phone import find_user_by_phone

from .config import get_settings
from .context import QueryContext
from .helpers import NOT_FOUND_MESSAGE, UNCLEAR_MESSAGE, WRITE_ACTION_MESSAGE
from .steps import PIPELINE

__all__ = [
    "answer_query",
    "get_user_by_phone",
    "not_linked_message",
    "google_not_connected_message",
    "NOT_FOUND_MESSAGE",
    "UNCLEAR_MESSAGE",
    "WRITE_ACTION_MESSAGE",
    "QueryContext",
    "PIPELINE",
]


def not_linked_message() -> str:
    web_url = get_settings().app.web_service_url
    if not web_url:
        return (
            "This number isn't linked to a Wi account yet. Register on the "
            "Wi web app and connect your Google account first, then add "
            "this number."
        )
    return (
        "This number isn't linked to a Wi account yet. Register at "
        f"{web_url} and connect your Google account first, then add this "
        "number."
    )


def google_not_connected_message() -> str:
    """Distinct from not_linked_message: this user DOES have a Wi account
    (their phone is linked to a real User row), they just haven't
    connected a Google account yet - demo or real (see
    wi_common.utils.demo.has_connected_google, checked right after
    this one in answer_pipeline.py). Without this, a signed-up-but-
    unconnected user querying over WhatsApp silently fell through to the
    real answer pipeline against an empty graph, getting a generic
    "I don't have information about that" instead of being told what to
    actually do.
    """
    web_url = get_settings().app.web_service_url
    if not web_url:
        return "You haven't connected a Google account yet - connect one on the Wi web app first, then ask again."
    return f"You haven't connected a Google account yet - connect one at {web_url} first, then ask again."


async def get_user_by_phone(phone_number: str) -> User | None:
    async with db_manager.session() as session:
        return await find_user_by_phone(session, phone_number)


async def answer_query(
    user_id: uuid.UUID, question: str, skip_intent_classification: bool = False,
) -> str:
    """skip_intent_classification=True is for a caller that has already
    decided this is a personal-data question through its own intent
    understanding (the LangGraph agent's tool-calling) - see
    QueryContext.skip_intent_classification's docstring. wi_demo (no
    agent of its own) always leaves this False.
    """
    ctx = QueryContext(
        user_id=user_id, question=question,
        skip_intent_classification=skip_intent_classification,
    )
    await run_pipeline(PIPELINE, ctx, is_done=lambda c: c.answer is not None)
    if ctx.answer is None:
        raise RuntimeError("answer pipeline ended without an answer")
    return ctx.answer
