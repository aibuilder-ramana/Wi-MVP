"""Google Cloud Tasks: one task per reminder occurrence, due at its fire
time, that calls wi-super-root's /internal/nudges/fire.

The task only says "this occurrence may be due now". Firing goes through
delivery.fire_occurrence, which claims the row once and checks it really
is due, so a duplicate, stale or racing task is a harmless no-op.

- Two regions. Every task is created in each queue of
  NUDGES_CLOUD_TASKS_QUEUE (comma-separated, e.g. europe-west1 and
  europe-west3). Whichever fires first sends; the other finds nothing due.
  If one region is down, the other still fires.
- Task names: occ-<occurrence>-<key>, with key = "<version>-<unix seconds>"
  (task_key). The same schedule twice is one task (Google answers 409),
  and a reminder moved back to an earlier time gets a new name because its
  version changed, so Google's reuse block on executed names never bites.
- The key of the task that fires an occurrence is stored on its row
  (nudge_occurrences.cloud_task_key), so every reminder maps to its exact
  task, and scheduling.reconcile creates any that is missing.
- Moved or closed reminders have their old task deleted (delete_fire).

Calls go to the Cloud Tasks REST API with a short-lived token for the
service account in NUDGES_CLOUD_TASKS_CREDENTIALS. Google signs each call
to us with an OIDC token for NUDGES_CLOUD_TASKS_INVOKER (audience = the
fire URL), checked by wi_common.security.service_auth.verify_google_oidc.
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


def task_key(version: int, fire_at: datetime) -> str:
    """What identifies one schedule of an occurrence."""
    return f"{version}-{int(fire_at.timestamp())}"


def task_id(occurrence_id: uuid.UUID, key: str) -> str:
    return f"occ-{occurrence_id.hex}-{key}"


def queues() -> list[str]:
    return [q.strip() for q in get_config().cloud_tasks_queue.split(",") if q.strip()]


def _region(queue: str) -> str:
    parts = queue.split("/")
    return parts[3] if len(parts) > 3 else "unknown"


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


def task_body(queue: str, occurrence_id: uuid.UUID, key: str, fire_at: datetime) -> dict[str, Any]:
    cfg = get_config()
    payload = json.dumps({"occurrence_id": str(occurrence_id)}).encode("utf-8")
    return {
        "task": {
            "name": f"{queue}/tasks/{task_id(occurrence_id, key)}",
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


async def _call(method: str, url: str, client: httpx.AsyncClient | None, body: dict[str, Any] | None = None) -> int:
    token = await asyncio.to_thread(_access_token)
    headers = {"Authorization": f"Bearer {token}"}
    if client is None:
        async with httpx.AsyncClient(timeout=10.0) as own:
            return (await own.request(method, url, json=body, headers=headers)).status_code
    return (await client.request(method, url, json=body, headers=headers)).status_code


async def schedule_fire(
    occurrence_id: uuid.UUID, fire_at: datetime, key: str, *, client: httpx.AsyncClient | None = None,
) -> str:
    """Creates the task in every queue. Returns "scheduled" when every
    region has it (created now, or already there), "partial" when at least
    one does, "failed" when none does. Never raises: reconcile retries
    whatever is not fully scheduled."""
    results: list[str] = []
    for queue in queues():
        try:
            status = await _call("POST", f"{_API}/{queue}/tasks", client,
                                 task_body(queue, occurrence_id, key, fire_at))
        except Exception:
            logger.warning("cloud task not created", exc_info=True,
                           extra={"occurrence_id": str(occurrence_id), "region": _region(queue)})
            status = 0
        result = "scheduled" if status == 200 else "exists" if status == 409 else "failed"
        if result == "failed" and status:
            logger.warning("cloud task not created (HTTP %d)", status,
                           extra={"occurrence_id": str(occurrence_id), "region": _region(queue)})
        telemetry.schedules.add(1, {"outcome": result, "region": _region(queue)})
        results.append(result)
    ok = sum(r != "failed" for r in results)
    return "scheduled" if results and ok == len(results) else "partial" if ok else "failed"


async def delete_fire(occurrence_id: uuid.UUID, key: str, *, client: httpx.AsyncClient | None = None) -> None:
    """Deletes an outdated task in every queue. Best effort: a task that
    already ran, or was never made, is fine (404); one that survives just
    finds nothing due when it fires."""
    for queue in queues():
        try:
            status = await _call("DELETE", f"{_API}/{queue}/tasks/{task_id(occurrence_id, key)}", client)
        except Exception:
            logger.info("old cloud task not deleted", exc_info=True,
                        extra={"occurrence_id": str(occurrence_id), "region": _region(queue)})
            continue
        outcome = "deleted" if status == 200 else "gone" if status == 404 else "failed"
        telemetry.deletes.add(1, {"outcome": outcome, "region": _region(queue)})
