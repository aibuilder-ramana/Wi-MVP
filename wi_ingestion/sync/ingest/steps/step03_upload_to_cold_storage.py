import logging

from wi_data_access.pipeline import Step
from wi_data_access.storage import get_cold_storage

from ..context import IngestionContext

logger = logging.getLogger("wi_ingestion")


class UploadToColdStorage(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        ctx.content_location = await get_cold_storage().put_ingestion_document_content(
            ctx.doc_id, ctx.content
        )
        # Best-effort, additive durability layer - a connector's raw
        # payload (e.g. Gmail's full API message response) wasn't kept
        # anywhere before this, so no assertion could point back to an
        # exact original message, only the derived/cleaned text. Never
        # lets a raw-storage failure (or a connector that provides no raw
        # payload at all) affect ingestion itself - content_location above
        # is what actually feeds the graph and is already durable by the
        # time this runs.
        raw_payload = ctx.raw_item.get("raw_payload") if isinstance(ctx.raw_item, dict) else None
        if raw_payload is not None:
            try:
                raw_location = await get_cold_storage().put_raw_message(ctx.doc_id, raw_payload)
                if ctx.processed is not None:
                    ctx.processed.setdefault("metadata", {})["raw_content_location"] = raw_location
            except Exception:
                logger.exception("failed to upload raw message to cold storage, continuing without it")
