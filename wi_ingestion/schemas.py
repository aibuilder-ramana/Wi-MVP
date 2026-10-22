"""Every request/response DTO wi_ingestion's own API routes use."""
from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel


class SyncRequest(BaseModel):
    user_id: str
    connector_types: Optional[List[str]] = None
    # How many days back to sync, from now - no caller has ever needed an
    # arbitrary absolute window (grepped: zero callers anywhere pass one),
    # so /sync/trigger only exposes this day-count; wi_ingestion's main.py
    # resolves it into the absolute (from_date, to_date)
    # IngestionPipeline.trigger_sync actually takes.
    max_days: Optional[int] = None


class CancelSyncRequest(BaseModel):
    connector_types: Optional[List[str]] = None


class SyncResponse(BaseModel):
    status: str
    results: Dict
    timestamp: datetime


class SeedSampleDataRequest(BaseModel):
    # Either identifies the user - user_id for callers that already know it
    # (e.g. wi_web_service's own signed-in-user flows, which may have no
    # reliable User.email to look up), email for admin/manual calls.
    email: Optional[str] = None
    user_id: Optional[str] = None


class SeedRealGoogleDataRequest(BaseModel):
    email: str


class ReclassifyRequest(BaseModel):
    entity_uuids: List[str]
    new_type: str
