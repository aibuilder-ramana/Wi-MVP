"""GET/PATCH /api/me's `expert`, asked of wi-expert (wi_common.security.gate).

/api/me is this service's own route (the user's settings, read by every app
page), so it is not forwarded; only its `expert` comes from wi-expert, which
owns the expert tables. It must never take /api/me down with it: when
wi-expert is down or answers anything unexpected, the error is logged and
`expert` is null, and the rest of /api/me answers as always.
"""
import logging
import uuid

import httpx
from pydantic import ValidationError

from llm_gateway.telemetry import current_trace_id
from wi_common.security.gate import EXPERT_SUMMARY_PATH, REQUEST_ID_HEADER, USER_ID_HEADER, ExpertSummary
from wi_common.security.service_auth import service_headers
from wi_web_service.experts.gate.proxy import CONNECT_SECONDS, get_client

logger = logging.getLogger("wi_web_service.experts.gate")

_TIMEOUT = httpx.Timeout(connect=CONNECT_SECONDS, read=10.0, write=10.0, pool=CONNECT_SECONDS)


async def expert_summary(user_id: uuid.UUID) -> ExpertSummary | None:
    """The user's expert summary, or None: no expert, onboarding off in
    wi-expert, or wi-expert not answering (logged as an error)."""
    headers = {**service_headers(), USER_ID_HEADER: str(user_id),
               REQUEST_ID_HEADER: current_trace_id() or uuid.uuid4().hex}
    try:
        response = await get_client().get(EXPERT_SUMMARY_PATH, headers=headers, timeout=_TIMEOUT)
    except httpx.HTTPError as error:
        logger.error("expert server unavailable", extra={"route": EXPERT_SUMMARY_PATH, "error": type(error).__name__})
        return None
    if response.status_code != 200:
        logger.error("expert server refused the expert summary",
                     extra={"route": EXPERT_SUMMARY_PATH, "status": response.status_code})
        return None
    try:
        body = response.json()
        return None if body is None else ExpertSummary.model_validate(body)
    except (ValueError, ValidationError):
        logger.error("expert server answered an unreadable expert summary", extra={"route": EXPERT_SUMMARY_PATH})
        return None
