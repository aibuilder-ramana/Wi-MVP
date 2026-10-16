"""See /docs/ARCHITECTURE.md for design rationale.

answer_query runs steps.PIPELINE, an ordered list of Step (see
wi_data_access.pipeline) - each one reads/writes the shared QueryContext
(context.py). One file per step, under steps/. To change, add, remove, or
reorder a step, see steps/__init__.py.

Demo vs real is NOT decided here - PIPELINE runs the exact same way for
every account, every step always runs. The one step that behaves
differently for a demo account (step01_classify_intent.py's
ClassifyIntent, which runs first) only ever substitutes WHICH account's
data the rest of the pipeline reads - see that step's docstring.
"""
import uuid
from typing import Optional

from wi_data_access.models import User
from wi_data_access.pipeline import run_pipeline
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import find_user_by_phone

from ..config import get_settings
from .context import QueryContext
from .helpers import NOT_FOUND_MESSAGE, UNCLEAR_MESSAGE, WRITE_ACTION_MESSAGE
from .steps import PIPELINE

__all__ = [
    "answer_query",
    "answer_query_full",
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
    wi_data_access.utils.demo.has_connected_google, checked right after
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


async def get_user_by_phone(phone_number: str) -> Optional[User]:
    async with db_manager.session() as session:
        return await find_user_by_phone(session, phone_number)


async def answer_query(user_id: uuid.UUID, question: str) -> str:
    ctx = await answer_query_full(user_id, question)
    return ctx.answer


async def answer_query_full(user_id: uuid.UUID, question: str) -> QueryContext:
    """Same as answer_query, but returns the whole QueryContext rather than
    just its answer - for callers that also need e.g.
    ctx.shadow_tool_decision (see answer_pipeline.py's _record_query_event
    call). answer_query itself stays a thin wrapper around this rather
    than changing its own return type, since it has other callers
    (expertise_demo_data's verification scripts) that only expect a str.
    """
    ctx = QueryContext(user_id=user_id, question=question)
    await run_pipeline(PIPELINE, ctx, is_done=lambda c: c.answer is not None)
    return ctx
