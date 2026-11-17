"""Shared state every ingestion pipeline step reads/writes.

A step marks the pipeline finished by setting `result`; process_and_ingest
(see runner.py) stops as soon as that happens.
"""
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Optional


@dataclass
class IngestionContext:
    user_id: uuid.UUID
    connection_id: uuid.UUID
    connector_type: str
    raw_item: Any
    processed: dict[str, Any] | None = None
    content: str = ""
    content_hash: str = ""
    source_row_id: Any = None
    doc_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    reference_time: datetime | None = None
    is_new: bool = False
    result: dict[str, Any] | None = None
