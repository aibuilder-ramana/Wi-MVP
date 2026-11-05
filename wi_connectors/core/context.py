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
    processed: Optional[Dict[str, Any]] = None
    content: str = ""
    content_hash: str = ""
    source_row_id: Any = None
    doc_id: Optional[uuid.UUID] = None
    document_id: Optional[uuid.UUID] = None
    content_location: Optional[str] = None
    reference_time: Optional[datetime] = None
    is_new: bool = False
    result: Optional[Dict[str, Any]] = None
