"""wi_demo's own, fully independent copy of the personal-RAG answer
pipeline - deliberately duplicated from wi_answer_query (2026-10), not
imported from it, so wi_demo has zero dependency on wi_answer_query and
your friend can change retrieval/synthesis behavior here freely without
touching (or needing to coordinate with) the real pipeline real accounts
use. The two will drift apart over time - that's the explicit point of
this split, not an accident to prevent.

answer_query runs steps.PIPELINE, an ordered list of Step (see
wi_data_access.pipeline) - each one reads/writes the shared QueryContext
(context.py). One file per step, under steps/. To change, add, remove, or
reorder a step, see steps/__init__.py.

This package has no demo-specific branching of its own - it IS the demo
path. wi_super_root's agent/pipeline.py decides whether a WhatsApp
message even reaches here at all (its early is_demo_user branch); once
it does, PIPELINE runs the same way for every call.
"""
import uuid
from typing import Optional

from wi_data_access.models import User
from wi_data_access.pipeline import run_pipeline
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import find_user_by_phone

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
    wi_data_access.utils.demo.has_connected_google, checked right before
    this package is ever reached).
    """
    web_url = get_settings().app.web_service_url
    if not web_url:
        return "You haven't connected a Google account yet - connect one on the Wi web app first, then ask again."
    return f"You haven't connected a Google account yet - connect one at {web_url} first, then ask again."


async def get_user_by_phone(phone_number: str) -> Optional[User]:
    async with db_manager.session() as session:
        return await find_user_by_phone(session, phone_number)


async def answer_query(
    user_id: uuid.UUID, question: str, skip_intent_classification: bool = False,
) -> str:
    """skip_intent_classification=True is for a caller that has already
    decided this is a personal-data question through its own intent
    understanding - see QueryContext.skip_intent_classification's
    docstring. wi_demo's own standalone webhook path (no agent of its
    own) always leaves this False.
    """
    ctx = QueryContext(
        user_id=user_id, question=question,
        skip_intent_classification=skip_intent_classification,
    )
    await run_pipeline(PIPELINE, ctx, is_done=lambda c: c.answer is not None)
    return ctx.answer
