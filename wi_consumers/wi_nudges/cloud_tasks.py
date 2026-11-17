"""Google Cloud Tasks: one task per reminder occurrence, due at its fire
time, that calls wi-super-root's /internal/nudges/fire.

The task only says "this occurrence may be due now". Firing still goes
through delivery.fire_occurrence, which claims the row once and checks it
really is due, so a stale task (the reminder was moved, snoozed, done) or
a duplicate delivery from Cloud Tasks is a harmless no-op.

Task names are derived from (occurrence, fire time): creating the same one
twice is rejected by Google (409) and counted as already scheduled, while
a new fire time gets its own task. Nothing is ever cancelled; the old task
simply finds nothing due.

Calls go to the Cloud Tasks REST API with a short-lived token for the
service account in NUDGES_CLOUD_TASKS_CREDENTIALS. Google signs each task's
call to us with an OIDC token for NUDGES_CLOUD_TASKS_INVOKER, audience =
the fire URL, checked by wi_common.security.service_auth.verify_google_oidc.
"""
import asyncio
import base64
import json
import logging
import threading
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from . import telemetry
from .config import get_config

logger = logging.getLogger("wi_nudges.cloud_tasks")

_API = "https://cloudtasks.googleapis.com/v2"
_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
# How long Cloud Tasks waits for our fire endpoint before counting a failed
# attempt (and retrying). A reminder is one WhatsApp send; a scheduled task
# runs the agent (up to agent_task_timeout_seconds, 75 s). Above that and the
# claim lease (90 s), so a slow run is never cut off and retried mid-way.
_DISPATCH_DEADLINE = "120s"

_credentials: Any = None
_credentials_lock = threading.Lock()


def task_id(occurrence_id: uuid.UUID, fire_at: datetime) -> str:
    """Stable per (occurrence, fire time): the same schedule twice is one task."""
    return f"occ-{occurrence_id.hex}-{int(fire_at.timestamp())}"


def _access_token() -> str:
    """A cached OAuth token for the service account, refreshed when stale.
    Blocking (google-auth uses requests): call through asyncio.to_thread."""
    global _credentials
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    with _credentials_lock:
        if _credentials is None:
            info = json.loads(get_config().cloud_tasks_credentials.get_secret_value())
            _credentials = service_account.Credentials.from_service_account_info(info, scopes=_SCOPES)
        if not _credentials.valid:
            _credentials.refresh(Request())
        token: str = _credentials.token
        return token


def task_body(occurrence_id: uuid.UUID, fire_at: datetime) -> dict[str, Any]:
    cfg = get_config()
    payload = json.dumps({"occurrence_id": str(occurrence_id)}).encode("utf-8")
    return {
        "task": {
            "name": f"{cfg.cloud_tasks_queue}/tasks/{task_id(occurrence_id, fire_at)}",
            "scheduleTime": fire_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "dispatchDeadline": _DISPATCH_DEADLINE,
            "httpRequest": {
                "httpMethod": "POST",
                "url": cfg.cloud_tasks_fire_url,
                "headers": {"Content-Type": "application/json"},
                "body": base64.b64encode(payload).decode("ascii"),
                "oidcToken": {"serviceAccountEmail": cfg.cloud_tasks_invoker, "audience": cfg.cloud_tasks_fire_url},
            },
        },
    }


async def schedule_fire(
    occurrence_id: uuid.UUID, fire_at: datetime, *, client: httpx.AsyncClient | None = None,
) -> str:
    """Creates the task. Returns "scheduled", "exists" or "failed"; never
    raises - the worker's sweep sends anything whose task could not be made."""
    cfg = get_config()
    try:
        token = await asyncio.to_thread(_access_token)
        url = f"{_API}/{cfg.cloud_tasks_queue}/tasks"
        headers = {"Authorization": f"Bearer {token}"}
        body = task_body(occurrence_id, fire_at)
        if client is None:
            async with httpx.AsyncClient(timeout=10.0) as own:
                response = await own.post(url, json=body, headers=headers)
        else:
            response = await client.post(url, json=body, headers=headers)
    except Exception:
        logger.error("cloud task not created; the sweep will send it", exc_info=True,
                     extra={"occurrence_id": str(occurrence_id)})
        outcome = "failed"
    else:
        if response.status_code == 200:
            outcome = "scheduled"
        elif response.status_code == 409:      # ALREADY_EXISTS: this exact schedule is already a task
            outcome = "exists"
        else:
            logger.error("cloud task not created (HTTP %d); the sweep will send it", response.status_code,
                         extra={"occurrence_id": str(occurrence_id), "error": response.text[:300]})
            outcome = "failed"
    telemetry.schedules.add(1, {"outcome": outcome})
    return outcome
