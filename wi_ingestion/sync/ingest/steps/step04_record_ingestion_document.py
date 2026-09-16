from wi_data_access.pipeline import Step
from wi_data_access.utils.database import db_manager

from .... import persistence
from ..context import IngestionContext


class RecordIngestionDocument(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        async with db_manager.session() as session:
            document = await persistence.upsert_ingestion_document(
                session, ctx.user_id, ctx.connector_type, ctx.source_row_id, ctx.doc_id,
                ctx.content_hash, ctx.content_location, ctx.processed.get("metadata"),
            )
            ctx.document_id = document.id
