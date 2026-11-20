"""Where Google calls Wi for reminders. Nothing else may: every request must
carry a Google-signed OIDC token for the NUDGES_CLOUD_TASKS_INVOKER service
account, with the endpoint's own URL as its audience.

POST /internal/nudges/fire - a reminder's Cloud Task, at its fire time
(wi_nudges.cloud_tasks). Goes through delivery.fire_occurrence (claim once,
then send), so a duplicate or stale task changes nothing. 200 with the
outcome when settled (sent, not due any more, paused, ...) so Cloud Tasks
stops; 500 on an unexpected error so it retries (the claim's lease stops a
retry from sending twice).

POST /internal/nudges/reconcile - Google Cloud Scheduler, every minute, from
each region (wi_nudges.scheduling.reconcile). Never sends: it only makes the
Cloud Tasks Postgres says should exist, and does the upkeep.
"""
import logging
import uuid
from collections.abc import Awaitable, Callable

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from wi_common.security.service_auth import verify_google_oidc
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig
from wi_nudges import delivery, scheduling
from wi_nudges.config import NudgesConfig, get_config

logger = logging.getLogger("wi_super_root.agent.channel.nudges_fire")

_sender = MetaWhatsAppClient(MetaWhatsAppConfig())


def _google_caller(audience_of: Callable[[NudgesConfig], str], purpose: str) -> Callable[..., Awaitable[None]]:
    async def check(authorization: str | None = Header(default=None)) -> None:
        cfg = get_config()
        if not cfg.cloud_tasks_enabled:
            raise HTTPException(status_code=404, detail="not found")
        if not verify_google_oidc(
            authorization, audience=audience_of(cfg), service_account=cfg.cloud_tasks_invoker, purpose=purpose,
        ):
            raise HTTPException(status_code=401, detail="unauthorized")
    return check


require_cloud_tasks_caller = _google_caller(lambda cfg: cfg.cloud_tasks_fire_url, "cloud tasks fire")
require_cloud_scheduler_caller = _google_caller(lambda cfg: cfg.cloud_tasks_reconcile_url, "cloud scheduler reconcile")

router = APIRouter(prefix="/internal/nudges")


class FireRequest(BaseModel):
    occurrence_id: uuid.UUID


class ReconcileRequest(BaseModel):
    region: str = "unknown"


@router.post("/fire", response_model=None, dependencies=[Depends(require_cloud_tasks_caller)])
async def fire(body: FireRequest) -> dict[str, str]:
    outcome = await delivery.fire_occurrence(_sender, body.occurrence_id)
    logger.info("reminder fired by cloud task", extra={"occurrence_id": str(body.occurrence_id), "outcome": outcome})
    return {"outcome": outcome}


@router.post("/reconcile", response_model=None, dependencies=[Depends(require_cloud_scheduler_caller)])
async def reconcile(body: ReconcileRequest) -> dict[str, int]:
    return await scheduling.reconcile(region=body.region[:32])
