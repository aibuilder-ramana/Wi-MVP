"""See /docs/ARCHITECTURE.md for design rationale.

answer_query runs steps.PIPELINE, an ordered list of Step (see
wi_data_access.pipeline) - each one reads/writes the shared QueryContext
(context.py). One file per step, under steps/. To change, add, remove, or
reorder a step, see steps/__init__.py.

get_answer wraps answer_query with the demo/real pipeline selection - the
decision of WHERE the main answer comes from belongs next to answer_query
itself, not in answer_pipeline.py (which only calls get_answer and has no
opinion on what's inside it). See get_answer's own docstring for the
three demo modes.
"""
import uuid
from typing import Optional, Tuple

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import User
from wi_data_access.pipeline import run_pipeline
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.demo import is_demo_user
from wi_data_access.utils.phone import find_user_by_phone

from ..config import get_settings
from ..expertise.demo_mock import get_mock_answer
from .context import QueryContext
from .helpers import NOT_FOUND_MESSAGE, UNCLEAR_MESSAGE, WRITE_ACTION_MESSAGE
from .steps import PIPELINE

__all__ = [
    "answer_query",
    "get_answer",
    "get_user_by_phone",
    "not_linked_message",
    "google_not_connected_message",
    "NOT_FOUND_MESSAGE",
    "UNCLEAR_MESSAGE",
    "WRITE_ACTION_MESSAGE",
    "QueryContext",
    "PIPELINE",
]

DEMO_NOT_FOUND_MESSAGE = "I don't have anything on that. Try asking about an upcoming flight, a bill, a meeting, or an appointment."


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
    ctx = QueryContext(user_id=user_id, question=question)
    await run_pipeline(PIPELINE, ctx, is_done=lambda c: c.answer is not None)
    return ctx.answer


async def _demo_answer_improvised(user_id, body: str, demo_config) -> Tuple[str, bool]:
    """Registered under "improvised" in _ANSWER_PIPELINES. The answer
    never reads this account's graph at all, only
    expertise/demo_mock.py's small fixed fact set - a genuine miss
    (get_mock_answer returns None) still needs a real reply sent back,
    unlike an addendum which can just be omitted, so this falls back to
    an honest "I don't have that" instead of silence.
    """
    mock_answer = await get_mock_answer(body, demo_config.cache_similarity_threshold)
    return (mock_answer if mock_answer is not None else DEMO_NOT_FOUND_MESSAGE), True


async def _demo_answer_persisted(user_id, body: str, demo_config) -> Tuple[str, bool]:
    """Registered under "persisted" - the main answer still reads this
    demo account's own real graph (same as a real account), only the
    separate recommendation addendum (expertise/__init__.py's
    get_recommendation_addendum) differs in this mode. Kept as its own
    registry entry rather than reusing "off"'s function so a future
    mode-specific change to persisted's main answer has somewhere to go
    without touching "off".
    """
    return await answer_query(user_id, body), False


async def _demo_answer_off(user_id, body: str, demo_config) -> Tuple[str, bool]:
    """Registered under "off" (and the fallback for any value this
    registry doesn't recognize) - a demo account's main answer is the
    real graph answer, identical to a real account's.
    """
    return await answer_query(user_id, body), False


# Keyed by wi_data_access.config.FeatureFlags.demo_answer_pipeline's
# value - add a new demo answer behavior by writing a function with this
# same (user_id, body, demo_config) signature and adding it here, no
# existing entry touched.
_ANSWER_PIPELINES = {
    "improvised": _demo_answer_improvised,
    "persisted": _demo_answer_persisted,
    "off": _demo_answer_off,
}


async def get_answer(user_id: uuid.UUID, body: str) -> Tuple[str, bool]:
    """Chooses the MAIN answer's own source. A real (non-demo) account
    always gets the real graph answer (answer_query); a demo account's
    answer is picked from _ANSWER_PIPELINES by
    FeatureFlags.demo_answer_pipeline. answer_pipeline.py's
    _answer_and_reply calls this instead of answer_query directly and has
    no opinion on demo vs real at all.

    Returns (answer, used_improvised_mock) - the second lets
    _answer_and_reply drop a same-turn external-fallback suggestion, since
    the improvised mock already claims to fully answer a find-a-service
    question with invented specific options (per
    DEMO_MOCK_ANSWER_SYSTEM_PROMPT rule 1) - suggesting an outside platform
    right after that contradicts an answer that already named someone. A
    real network match doesn't have this problem, since it's genuinely new
    information the mock couldn't have had.
    """
    if not await is_demo_user(user_id):
        return await answer_query(user_id, body), False
    demo_config = get_settings().demo
    pipeline = _ANSWER_PIPELINES.get(
        get_data_access_settings().feature_flags.demo_answer_pipeline, _demo_answer_off,
    )
    return await pipeline(user_id, body, demo_config)
