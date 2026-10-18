"""One file per step (see wi_data_access.pipeline for the interface each
implements). INGEST_PIPELINE is the order they run in - reorder, add, or
remove a step by editing this list; nothing else needs to change.
"""
from wi_data_access.pipeline import Step

from ..context import IngestionContext
from .step01_process_raw_item import ProcessRawItem
from .step01c_extract_topics import ExtractTopics
from .step02_persist_source_row import PersistSourceRow
from .step03_upload_to_cold_storage import UploadToColdStorage
from .step04_record_ingestion_document import RecordIngestionDocument
from .step05_push_to_graph import PushToGraph
from .step05b_write_supersedes_edge import WriteSupersedesEdge
from .step05c_write_attends_edges import WriteAttendsEdges
from .step06_mark_graph_synced import MarkGraphSynced
from .step07_build_ingested_result import BuildIngestedResult

INGEST_PIPELINE: list[Step[IngestionContext]] = [
    ProcessRawItem(),
    # ExtractTopics() re-enabled 2026-09-30: category_count_* golden
    # questions (0/11 pass) confirmed the free-text path structurally
    # cannot answer "how many people emailed about category X" - a
    # category is a property on a Topic node, not searchable text, so no
    # keyword search finds it. Re-enabled alongside
    # ClassifyStructuredIntent()/RunStructuredQuery() in
    # wi_super_root/query/steps/__init__.py, which reads TopicLink.
    ExtractTopics(),
    PersistSourceRow(),
    UploadToColdStorage(),
    RecordIngestionDocument(),
    PushToGraph(),
    WriteSupersedesEdge(),
    WriteAttendsEdges(),
    MarkGraphSynced(),
    BuildIngestedResult(),  # always last - guarantees ctx.result is never None
]

__all__ = [
    "INGEST_PIPELINE",
    "BuildIngestedResult",
    "ExtractTopics",
    "MarkGraphSynced",
    "PersistSourceRow",
    "ProcessRawItem",
    "PushToGraph",
    "RecordIngestionDocument",
    "UploadToColdStorage",
    "WriteAttendsEdges",
    "WriteSupersedesEdge",
]
