"""One file per step (see wi_data_access.pipeline for the interface each
implements). INGEST_PIPELINE is the order they run in - reorder, add, or
remove a step by editing this list; nothing else needs to change.
"""
from wi_data_access.pipeline import Step

from ..context import IngestionContext
from .step01_process_raw_item import ProcessRawItem
from .step01b_extract_financial_transaction import ExtractFinancialTransaction
from .step01c_extract_topics import ExtractTopics
from .step02_persist_source_row import PersistSourceRow
from .step03_upload_to_cold_storage import UploadToColdStorage
from .step04_record_ingestion_document import RecordIngestionDocument
from .step05_push_to_graph import PushToGraph
from .step05b_write_supersedes_edge import WriteSupersedesEdge
from .step06_mark_graph_synced import MarkGraphSynced
from .step07_build_ingested_result import BuildIngestedResult

INGEST_PIPELINE: list[Step[IngestionContext]] = [
    ProcessRawItem(),
    # ExtractFinancialTransaction() disabled 2026-09-29 at the user's
    # request - deferred, not removed. Re-add this line to resume writing
    # structured Transaction rows for new emails; existing rows already in
    # Postgres are untouched by this change.
    # ExtractTopics() disabled 2026-09-29 at the user's request - deferred,
    # not removed. Its only reader was the now-also-disabled structured
    # query pipeline (structured/people.py, cross_type.py, topics.py); with
    # that off, this step was running a real LLM call per item and writing
    # to TopicLink for nothing. Re-add this line alongside re-enabling
    # ClassifyStructuredIntent()/RunStructuredQuery() in
    # wi_super_root/query/steps/__init__.py.
    PersistSourceRow(),
    UploadToColdStorage(),
    RecordIngestionDocument(),
    PushToGraph(),
    WriteSupersedesEdge(),
    MarkGraphSynced(),
    BuildIngestedResult(),  # always last - guarantees ctx.result is never None
]

__all__ = [
    "INGEST_PIPELINE",
    "BuildIngestedResult",
    "ExtractFinancialTransaction",
    "ExtractTopics",
    "MarkGraphSynced",
    "PersistSourceRow",
    "ProcessRawItem",
    "PushToGraph",
    "RecordIngestionDocument",
    "UploadToColdStorage",
    "WriteSupersedesEdge",
]
