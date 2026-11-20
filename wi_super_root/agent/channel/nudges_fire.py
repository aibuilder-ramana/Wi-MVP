"""POST /internal/nudges/fire - where a reminder's Cloud Task lands at its
fire time (wi_nudges.cloud_tasks).

Only Google may call it: every request must carry a Google-signed OIDC
token for the NUDGES_CLOUD_TASKS_INVOKER service account with this exact
URL as its audience. Firing goes through wi_nudges.delivery.fire_occurrence
(claim once, then send), so a duplicate or stale task changes nothing.

Responses: 200 with the outcome for anything that is settled (sent, not
due any more, paused, ...), so Cloud Tasks stops; 500 on an unexpected
error, so Cloud Tasks retries with backoff (the claim's lease stops a
retry from sending twice).
"""
import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from wi_common.security.service_auth import verify_google_oidc
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig
from wi_nudges import delivery
from wi_nudges.config import get_config

logger = logging.getLogger("wi_super_root.agent.channel.nudges_fire")

_sender = MetaWhatsAppClient(MetaWhatsAppConfig())


async def require_cloud_tasks_caller(authorization: str | None = Header(default=None)) -> None:
    cfg = get_config()
    if not cfg.cloud_tasks_enabled:
        raise HTTPException(status_code=404, detail="not found")
    if not verify_google_oidc(
        authorization, audience=cfg.cloud_tasks_fire_url, service_account=cfg.cloud_tasks_invoker,
        purpose="cloud tasks fire",
    ):
        raise HTTPException(status_code=401, detail="unauthorized")


router = APIRouter(prefix="/internal/nudges", dependencies=[Depends(require_cloud_tasks_caller)])


class FireRequest(BaseModel):
    occurrence_id: uuid.UUID


@router.post("/fire", response_model=None)
async def fire(body: FireRequest) -> dict[str, str]:
    outcome = await delivery.fire_occurrence(_sender, body.occurrence_id)
    logger.info("reminder fired by cloud task", extra={"occurrence_id": str(body.occurrence_id), "outcome": outcome})
    return {"outcome": outcome}
