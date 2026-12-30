"""Run synchronous Google calls off the event loop and consume each write approval once."""
import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any, ParamSpec

from googleapiclient.errors import HttpError
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.telemetry import get_meter
from wi_super_root.agent.connections.google import UNAVAILABLE_ARTIFACT_KIND

logger = logging.getLogger(__name__)
_failures = get_meter("wi.google").create_counter("wi.google.request_failed", unit="{request}")
_Params = ParamSpec("_Params")
_Reply = tuple[str, dict[str, Any] | None]
REQUEST_TIMEOUT = 15
EMAIL_UNKNOWN = "I couldn't confirm whether Gmail sent your email. Check Sent before trying again."
CALENDAR_UNKNOWN = "I couldn't confirm the change. Check Google Calendar before trying again."


class RequestFailed(Exception):
    """Only contains a safe, user-facing explanation."""


def explain_errors(fn: Callable[_Params, Awaitable[_Reply]]) -> Callable[_Params, Awaitable[_Reply]]:
    @wraps(fn)
    async def wrapped(*args: _Params.args, **kwargs: _Params.kwargs) -> _Reply:
        try:
            return await fn(*args, **kwargs)
        except RequestFailed as error:
            return str(error), {"kind": UNAVAILABLE_ARTIFACT_KIND, "text": str(error)}
    return wrapped


async def execute(request: Any, *, approval: PendingAgentAction | None = None) -> Any:
    """Time out the caller even when a worker is still waiting for Google."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(request.execute), timeout=REQUEST_TIMEOUT)
    except Exception as error:  # noqa: BLE001 - isolate provider and transport errors, including malformed replies
        status = error.resp.status if isinstance(error, HttpError) else None
        rejected = status is not None and 400 <= status < 500 and status != 408
        unknown = approval is not None and not rejected
        _failures.add(1, {"write": approval is not None, "unknown": unknown, "status": str(status or "transport")})
        logger.warning("Google request failed status=%s reason=%s", status, type(error).__name__)
        if approval is not None:
            if unknown:
                raise RequestFailed(EMAIL_UNKNOWN if approval.kind == "send_email" else CALENDAR_UNKNOWN) from None
            approval.executed_result = {"outcome": "rejected"}
        if status == 403:
            message = "Google denied this request. Check the permissions for this account in Connectors."
        elif status in (404, 410):
            message = "Google couldn't find that item. Check whether it was moved or deleted."
        elif status == 429:
            message = "Google is busy. Please try again in a few minutes."
        elif rejected:
            message = "Google declined the request. Check the details and try again."
        else:
            message = "I couldn't reach Google right now. Please try again in a moment."
        raise RequestFailed(message) from None


async def submit(request: Any, action: PendingAgentAction, session: AsyncSession) -> Any:
    """Consume the approval while holding its row lock, before a non-idempotent request.

    CANCELLED closes the pending confirmation. Only a verified response moves
    it to EXECUTED. A lost response or process crash must never let the sweep
    send it again. The outcome distinguishes this from a user cancellation.
    """
    action.status = PendingActionStatus.CANCELLED
    action.executed_result = {"outcome": "unconfirmed"}
    await session.commit()
    return await execute(request, approval=action)
